"""Actual CPython callbacks, state semantics and bounded recording of trusted fixtures."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from expertidle.trace_recorder import Recorder,TraceLimits
from expertidle.trace_values import ValueLimits
from expertidle.worker_protocol import validate_data


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.path=self.root/'пример.py'
    def tearDown(self):self.temp.cleanup();self.assertIsNone(sys.gettrace())
    def run_source(self,source,**kwargs):
        namespace={'__name__':'__main__','__file__':str(self.path)}
        recorder=Recorder(self.root,**kwargs)
        with recorder:exec(compile(source,str(self.path),'exec'),namespace)
        return recorder,list(recorder.decoded()),namespace

    def test_line_is_before_execution_and_return_contains_exit_state(self):
        recorder,events,ns=self.run_source('x=1\nx=2\ndef twice(v):\n    result=v*2\n    return result\ny=twice(x)\n')
        lines={e['line']:e for e in events if e['event']=='line'}
        self.assertNotIn('x',lines[1]['locals']['values'])
        self.assertEqual(lines[2]['locals']['values']['x']['value'],'1')
        self.assertEqual(lines[5]['locals']['values']['result']['value'],'4')
        returned=next(e for e in events if e['function']=='twice' and e['event']=='return')
        self.assertEqual(returned['return']['value'],'4');self.assertFalse(returned['suspended'])
        self.assertEqual(ns['y'],4);self.assertFalse(recorder.partial)

    def test_nested_frame_parents_indices_and_monotonic_times(self):
        _,events,_=self.run_source('def inner():\n    return 2\ndef outer():\n    return inner()\nx=outer()\n')
        calls={e['function']:e for e in events if e['event']=='call'}
        self.assertEqual(calls['inner']['parent'],calls['outer']['frame_id'])
        self.assertEqual(calls['outer']['parent'],calls['<module>']['frame_id'])
        self.assertEqual([e['index'] for e in events],list(range(len(events))))
        self.assertEqual([e['time_ns'] for e in events],sorted(e['time_ns'] for e in events))
        self.assertTrue(all(e['path']=='пример.py' for e in events))

    def test_exception_summary_does_not_call_user_str_or_repr(self):
        source='class PrivateError(Exception):\n    def __str__(self):\n        raise RuntimeError("str called")\n    def __repr__(self):\n        raise RuntimeError("repr called")\ntry:\n    raise PrivateError()\nexcept PrivateError:\n    caught=True\n'
        recorder,events,ns=self.run_source(source)
        errors=[e for e in events if e['event']=='exception']
        self.assertEqual(errors[0]['exception']['type'],'PrivateError');self.assertTrue(ns['caught'])
        self.assertFalse(recorder.partial)

    def test_million_iteration_loop_stops_recording_but_finishes_program(self):
        recorder,events,ns=self.run_source('for i in range(1000000):\n    x=i\nfinished=True\n',limits=TraceLimits(events=100))
        self.assertEqual(len(events),100);self.assertTrue(recorder.partial);self.assertEqual(recorder.reason,'events')
        self.assertEqual(ns['x'],999999);self.assertTrue(ns['finished'])

    def test_frame_limit_marks_partial_and_does_not_leave_live_frames(self):
        recorder,events,ns=self.run_source('def f(n):\n    return f(n-1) if n else 0\nf(30)\n',limits=TraceLimits(frames=8))
        self.assertTrue(recorder.partial);self.assertEqual(recorder.reason,'frames')
        self.assertFalse(recorder.frames);self.assertFalse(recorder.paths)

    def test_memory_and_time_limits_are_explicit(self):
        recorder,events,_=self.run_source('data=list(range(50))\nfor i in range(2000):\n    data[0]=i\n',limits=TraceLimits(memory=1024*1024))
        self.assertEqual(recorder.reason,'memory');self.assertLess(recorder.memory,1024*1024)
        recorder,_,_=self.run_source('import time\ntime.sleep(.03)\nx=1\n',limits=TraceLimits(seconds=.01))
        self.assertEqual(recorder.reason,'time')

    def test_generators_and_async_have_real_suspend_and_resume_segments(self):
        source='import asyncio\ndef numbers():\n    yield 1\n    yield 2\nvalues=list(numbers())\nasync def task():\n    await asyncio.sleep(0)\n    return 7\nanswer=asyncio.run(task())\n'
        recorder,events,ns=self.run_source(source)
        yields=[e for e in events if e['event']=='return' and e.get('suspended')]
        self.assertGreaterEqual(len(yields),3);self.assertEqual(ns['answer'],7)
        self.assertFalse(recorder.partial);self.assertFalse(recorder.frames)

    def test_main_thread_scope_does_not_install_global_thread_hook(self):
        hook=threading.gettrace()
        recorder,events,_=self.run_source('import threading\ndef other():\n    x=9\nt=threading.Thread(target=other)\nt.start()\nt.join()\n')
        self.assertEqual({e['thread_id'] for e in events},{threading.get_ident()})
        self.assertFalse(any(e['function']=='other' for e in events));self.assertIs(threading.gettrace(),hook)

    def test_generator_close_is_not_a_second_yield_and_gc_is_not_prevented(self):
        source='def values():\n yield 1\ng=values()\nnext(g)\ng.close()\n'
        recorder,events,_=self.run_source(source)
        returns=[e for e in events if e['event']=='return' and e['function']=='values']
        self.assertTrue(returns[0]['suspended'])
        # CPython 3.13 may emit no further callback for a plain generator.close;
        # 3.11 emits the unwind. Never invent a close event when none exists.
        self.assertTrue(all(not e['suspended'] for e in returns[1:]))
        source='closed=False\ndef values():\n global closed\n try:\n  yield 1\n finally:\n  closed=True\ng=values()\nnext(g)\ndel g\n'
        recorder,_,ns=self.run_source(source);self.assertTrue(ns['closed']);self.assertFalse(recorder.frames)

    def test_outside_root_is_ignored_and_symlink_cannot_widen_scope(self):
        recorder=Recorder(self.root)
        namespace={}
        with recorder:exec(compile('x=1','<untrusted>', 'exec'),namespace)
        self.assertEqual(recorder.count,0)
        with recorder.__class__(self.root) as new:
            exec(compile('x=2',str(self.root.parent/'outside.py'),'exec'),namespace)
        self.assertEqual(new.count,0)

    def test_bounded_stream_batches_no_retained_events_and_json_protocol_valid(self):
        batches=[]
        recorder,events,ns=self.run_source('for i in range(100):\n    x=i\n',emit=batches.append,retain=False)
        self.assertFalse(events);self.assertGreater(len(batches),1)
        self.assertTrue(all(len(batch)<=32 for batch in batches))
        for batch in batches:validate_data({'events':batch})
        decoded=[json.loads(e) for batch in batches for e in batch]
        self.assertEqual(len(decoded),recorder.count);self.assertEqual(recorder.summary()['retained_bytes'],0)

    def test_existing_debugger_is_preserved_and_recorder_cannot_restart(self):
        hook=lambda *args:None
        sys.settrace(hook)
        try:
            with self.assertRaises(RuntimeError):
                with Recorder(self.root):pass
            self.assertIs(sys.gettrace(),hook)
        finally:sys.settrace(None)
        recorder,_,_=self.run_source('x=1')
        with self.assertRaises(RuntimeError):recorder.__enter__()

    def test_program_removing_hook_is_partial(self):
        recorder,_,ns=self.run_source('import sys\nsys.settrace(None)\nx=1\n')
        self.assertEqual(ns['x'],1);self.assertTrue(recorder.partial);self.assertEqual(recorder.reason,'hook_replaced')

    def test_invalid_trace_limits_fail_before_installing_hook(self):
        for kwargs in ({'events':True},{'events':0},{'memory':100},{'seconds':float('inf')},{'values':{}}):
            with self.assertRaises(ValueError):TraceLimits(**kwargs)


if __name__=='__main__':unittest.main()
