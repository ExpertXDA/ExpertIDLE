"""Real owned execution workers: unsaved source, input, failures, cancellation."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
import uuid

from expertidle.minimap_source import SourceBuffer
from expertidle.worker_manager import WorkerManager,WorkerLimits


class ExecutionWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE запись тест ')
        self.root=Path(self.temp.name);self.manager=WorkerManager(limits=WorkerLimits(max_workers=1))
        self.buffers=[]
    def tearDown(self):
        self.manager.close()
        for buffer in self.buffers:buffer.close()
        self.temp.cleanup()
    def submit(self,source,**overrides):
        buffer=SourceBuffer(source,{});self.buffers.append(buffer)
        payload={'buffer':buffer.description,'path':str(self.root/'dirty.py'),'root':str(self.root)}
        payload.update(overrides)
        return self.manager.submit('trace.run',payload,project_id='trace-test',document_id=uuid.uuid4().hex,revision=4,run_id=uuid.uuid4().hex,cwd=str(self.root))
    def collect(self,identity,seconds=15):
        events=[];end=time.monotonic()+seconds
        while time.monotonic()<end:
            events.extend(self.manager.drain())
            terminal=next((e for e in events if e.message['request_id']==identity and e.message.get('status') in ('completed','failed','cancelled')),None)
            if terminal:return events,terminal
            time.sleep(.01)
        self.fail('Trace worker did not terminate')
    def records(self,events):
        return [json.loads(raw) for e in events for raw in e.message.get('payload',{}).get('events',[])]

    def test_unsaved_snapshot_executes_only_after_submit_and_keeps_disk_original(self):
        original=self.root/'dirty.py';original.write_text('original=1\n',encoding='utf-8')
        source='from pathlib import Path\nPath("sentinel").write_text("yes")\nx=4\nprint("Привет",x)\n'
        self.assertFalse((self.root/'sentinel').exists())
        identity=self.submit(source);events,terminal=self.collect(identity)
        self.assertEqual(terminal.message['status'],'completed',terminal.message)
        self.assertEqual(terminal.message['payload']['program_status'],'completed')
        self.assertEqual(terminal.message['payload']['source_hash'],hashlib.sha256(source.encode()).hexdigest())
        self.assertEqual(original.read_text(encoding='utf-8'),'original=1\n')
        self.assertEqual((self.root/'sentinel').read_text(),'yes');self.assertIn('Привет 4',terminal.stdout)
        records=self.records(events);self.assertGreater(len(records),3)
        self.assertTrue(all(e['path']=='dirty.py' for e in records));self.assertEqual(terminal.exit_code,0)

    def test_argv_stdin_and_main_module_identity_are_real(self):
        source='import sys, __main__\nanswer=input("Имя: ")\nprint(sys.argv[1],answer,__main__.__file__==__file__)\n'
        events,terminal=self.collect(self.submit(source,argv=['с пробелом'],stdin='🦎\n'))
        self.assertEqual(terminal.message['status'],'completed');self.assertIn('с пробелом 🦎 True',terminal.stdout)

    def test_stdout_fragments_keep_temporal_order_between_variable_snapshots(self):
        source='x=0\nprint("zero")\nx=1\nprint("one")\nx=2\n'
        events,terminal=self.collect(self.submit(source));records=self.records(events)
        output=[row for row in records if row['event']=='stdout' and row['output'].strip()]
        self.assertEqual([row['output'] for row in output],['zero','one']);self.assertEqual([row['locals']['values']['x']['value'] for row in output],['0','1'])
        self.assertLess(output[0]['index'],output[1]['index']);self.assertLessEqual(output[0]['time_ns'],output[1]['time_ns']);self.assertEqual(terminal.stdout.splitlines(),['zero','one'])

    def test_exception_and_syntax_error_are_not_reported_as_program_success(self):
        for source,kind in [('raise ValueError("private")\n','ValueError'),('if :\n','SyntaxError')]:
            events,terminal=self.collect(self.submit(source))
            result=terminal.message['payload'];self.assertEqual(result['program_status'],'error')
            self.assertEqual(result['exception']['type'],kind)
            if kind=='ValueError':self.assertEqual(result['exception']['arguments']['items'][0]['value'],'private')
            self.assertEqual(terminal.exit_code,0)

    def test_unknown_exception_does_not_run_str_or_repr(self):
        source='class Private(Exception):\n def __str__(self):\n  open("str_called","w").write("bad")\n  return "secret"\n def __repr__(self):\n  open("repr_called","w").write("bad")\n  return "secret"\nraise Private()\n'
        events,terminal=self.collect(self.submit(source))
        self.assertEqual(terminal.message['payload']['program_status'],'error')
        self.assertFalse((self.root/'str_called').exists());self.assertFalse((self.root/'repr_called').exists())

    def test_event_limit_has_explicit_partial_and_program_reaches_end(self):
        source='for i in range(1000000):\n x=i\nprint("finished",x)\n'
        events,terminal=self.collect(self.submit(source,limits={'events':100}))
        result=terminal.message['payload'];self.assertTrue(result['partial_trace']);self.assertEqual(result['reason'],'events')
        self.assertEqual(len(self.records(events)),100);self.assertIn('finished 999999',terminal.stdout)

    def test_scope_validation_rejects_outside_path_before_execution(self):
        events,terminal=self.collect(self.submit('open("bad","w").write("bad")',path=str(self.root.parent/'outside.py')))
        self.assertEqual(terminal.message['status'],'failed');self.assertFalse((self.root/'bad').exists())

    def test_cancellation_during_native_sleep_keeps_received_partial_and_exits(self):
        identity=self.submit('import time\nfor i in range(40):\n x=i\ntime.sleep(60)\n')
        received=[];end=time.monotonic()+10
        while time.monotonic()<end and not self.records(received):
            received.extend(self.manager.drain());time.sleep(.01)
        self.assertTrue(self.records(received));self.manager.cancel(identity)
        rest,terminal=self.collect(identity);self.assertEqual(terminal.message['status'],'cancelled')
        end=time.monotonic()+5
        while time.monotonic()<end and self.manager.stats()['threads']:time.sleep(.01)
        self.assertEqual(self.manager.stats()['active'],0);self.assertEqual(self.manager.stats()['threads'],0)


if __name__=='__main__':unittest.main()
