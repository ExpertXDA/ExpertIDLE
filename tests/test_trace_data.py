"""Strict untrusted event decoding and detached indexed replay of actual recordings."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from expertidle.trace_data import TraceStore,TraceFormatError,decode_event,portable_path,MAX_EVENT_BYTES
from expertidle.trace_recorder import Recorder,TraceLimits
from expertidle.trace_values import ValueLimits


class TraceDataTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def record(self,source,limits=None):
        recorder=Recorder(self.root,limits=limits)
        with recorder:exec(compile(source,str(self.root/'пример.py'),'exec'),{'__name__':'__main__'})
        return recorder
    def store(self,recorder,**kwargs):
        store=TraceStore(uuid.uuid4().hex,**kwargs)
        for raw in recorder.events:self.assertTrue(store.append(raw))
        store.finish(recorder.summary());return store

    def test_actual_recording_roundtrip_and_random_access_do_not_execute_again(self):
        sentinel=self.root/'executed'
        source='from pathlib import Path\nPath('+repr(str(sentinel))+').write_text("first")\nx=1\nx=2\n'
        recorder=self.record(source);store=self.store(recorder,sources={'пример.py':source})
        sentinel.write_text('unchanged')
        for index in reversed(range(len(store))):self.assertEqual(store.event(index)['index'],index)
        self.assertEqual(sentinel.read_text(),'unchanged');self.assertEqual(store.sources['пример.py'],source)
        self.assertTrue(store.closed);self.assertFalse(store.partial)

    def test_stack_returns_parent_state_at_selected_time_not_end_of_run(self):
        recorder=self.record('def child(v):\n    result=v*2\n    return result\nx=1\ny=child(x)\nx=99\n')
        store=self.store(recorder)
        index=next(i for i in range(len(store)) if store.event(i)['function']=='child' and store.event(i)['event']=='return')
        frames=store.stack(index)
        self.assertEqual([f['function'] for f in frames],['child','<module>'])
        self.assertEqual(frames[0]['return']['value'],'2');self.assertEqual(frames[1]['locals']['values']['x']['value'],'1')

    def test_search_uses_compact_indexes_and_hotspots_count_only_real_line_events(self):
        recorder=self.record('def work():\n for i in range(3):\n  x=i\nwork()\n')
        store=self.store(recorder)
        found=store.search('WORK')
        self.assertTrue(found);self.assertTrue(all(store.event(i)['function']=='work' for i in found))
        self.assertEqual(len(store.search('',limit=2)),2)
        self.assertEqual(store.hotspots('пример.py')[3],3)
        self.assertEqual(store.hotspots('missing.py'),{})

    def test_partial_prefix_remains_replayable_and_source_hash_is_stable(self):
        recorder=self.record('for i in range(1000):\n x=i\n',TraceLimits(events=30))
        store=self.store(recorder,sources={'пример.py':'x=1\n'})
        self.assertTrue(store.partial);self.assertEqual(store.reason,'events');self.assertEqual(len(store),30)
        self.assertTrue(store.stack(29));self.assertEqual(len(store.source_hashes['пример.py']),64)

    def test_cancel_and_missing_terminal_do_not_imply_complete_recording(self):
        recorder=self.record('x=1\n');store=TraceStore(uuid.uuid4().hex)
        store.append(recorder.events[0]);store.finish(terminal='cancelled')
        self.assertTrue(store.partial);self.assertEqual(store.reason,'cancelled')
        other=TraceStore(uuid.uuid4().hex);other.append(recorder.events[0])
        with self.assertRaises(TraceFormatError):other.finish({'event_count':1,'partial_trace':False})

    def test_rejects_duplicate_keys_nonfinite_invalid_utf8_deep_and_oversized_json(self):
        for raw in (b'{"index":1,"index":2}',b'{"value":NaN}',b'\xff',b'['*10000+b']'*10000,b'x'*(MAX_EVENT_BYTES+1)):
            with self.subTest(raw=raw[:50]),self.assertRaises(TraceFormatError):decode_event(raw)

    def test_rejects_unknown_resources_fake_frame_ids_types_and_value_callbacks(self):
        base=json.loads(self.record('x=1\n').events[0])
        for changes in ({'event':'execute'},{'index':True},{'depth':True},{'parent':1},{'payload':'exec()'},
                        {'locals':{'values':{'x':{'kind':'pickle','value':'bad'}},'truncated':False,'nodes':1}}):
            with self.subTest(changes=changes),self.assertRaises(TraceFormatError):decode_event(json.dumps({**base,**changes}))

    def test_invalid_references_lengths_depth_and_unordered_flags_are_rejected(self):
        base=json.loads(self.record('x=1\n').events[0])
        bad=[{'kind':'reference','ref':1},{'kind':'str','value':'x','size':2,'truncated':False},
             {'kind':'list','ref':1,'size':0,'items':[],'truncated':False,'unordered':True},
             {'kind':'bytes','value':'ff0','size':2,'truncated':False},
             {'kind':'float','value':'1e999999999999999999999999999999999999'},
             {'kind':'set','ref':1,'size':0,'items':[],'truncated':False}]
        for node in bad:
            event=copy.deepcopy(base);event['locals']={'values':{'x':node},'truncated':False,'nodes':20}
            with self.subTest(node=node),self.assertRaises(TraceFormatError):decode_event(json.dumps(event))

    def test_shared_containers_cycles_and_all_safe_kinds_validate(self):
        source='a=[]\na.append(a)\nb=a\nx={"k":(1,True,None,1.2,3j,b"x",{2},frozenset({3}))}\n'
        recorder=self.record(source);store=self.store(recorder)
        self.assertGreater(len(store),3)

    def test_cross_run_order_and_parent_corruption_are_rejected_before_append(self):
        recorder=self.record('def f():\n return 1\nx=f()\n');events=list(recorder.decoded())
        for change in ('index','thread_id','time_ns','parent'):
            store=TraceStore(uuid.uuid4().hex);first=copy.deepcopy(events[0]);bad=copy.deepcopy(events[1])
            if change=='time_ns':first['time_ns']=1000000
            store.append(json.dumps(first))
            if change=='index':bad['index']=20
            elif change=='thread_id':bad['thread_id']+=1
            elif change=='time_ns':bad['time_ns']=0
            else:bad['parent']=1;bad['depth']=1
            with self.subTest(change=change),self.assertRaises(TraceFormatError):store.append(json.dumps(bad))
            self.assertEqual(len(store),1)

    def test_portable_paths_reject_absolute_traversal_windows_ads_and_backslash(self):
        for path in ('../x.py','a/../x.py','/x.py','C:/x.py','x.py:stream','a\\x.py','a//x.py','a/./x.py','a/','\0x'):
            with self.subTest(path=path),self.assertRaises(TraceFormatError):portable_path(path)
        self.assertEqual(portable_path('папка/x.py'),'папка/x.py')

    def test_retained_memory_and_event_limit_stop_without_partial_mutation(self):
        recorder=self.record('for i in range(2000):\n x=i\n')
        store=TraceStore(uuid.uuid4().hex,max_events=10)
        for raw in recorder.events:
            if not store.append(raw):break
        self.assertEqual(len(store),10);self.assertEqual(store.reason,'events')
        store=TraceStore(uuid.uuid4().hex,max_bytes=1024*1024)
        for raw in recorder.events:
            if not store.append(raw):break
        self.assertTrue(store.partial);self.assertEqual(store.reason,'memory');self.assertLessEqual(store.cost,store.max_bytes)

    def test_clear_releases_indexes_sources_and_forbids_further_append(self):
        recorder=self.record('x=1\n');store=self.store(recorder,sources={'пример.py':'x=1\n'})
        store.clear();self.assertEqual(len(store),0);self.assertFalse(store.frames);self.assertFalse(store.sources);self.assertEqual(store.cost,0)
        with self.assertRaises(RuntimeError):store.append(recorder.events[0])

    def test_return_count_mismatch_and_out_of_order_child_return_are_rejected(self):
        recorder=self.record('def f():\n return 1\nf()\n');store=TraceStore(uuid.uuid4().hex)
        for raw in recorder.events:store.append(raw)
        with self.assertRaises(TraceFormatError):store.finish({'event_count':len(store)+1,'partial_trace':False})
        store=TraceStore(uuid.uuid4().hex)
        for raw in recorder.events:
            event=json.loads(raw)
            if event['event']=='call' and event['function']=='f':
                store.append(raw);bad=json.loads(recorder.events[-1]);bad['index']=len(store);bad['time_ns']=store.last_time+1
                with self.assertRaises(TraceFormatError):store.append(json.dumps(bad))
                break
            store.append(raw)


if __name__=='__main__':unittest.main()
