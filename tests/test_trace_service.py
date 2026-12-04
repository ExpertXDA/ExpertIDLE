"""Real background consumer/owned worker integration and idle lifecycle."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import uuid
from expertidle.trace_service import TraceService,TraceBusy


class TraceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE history service тест ');self.root=Path(self.temp.name)
        self.service=TraceService(idle_seconds=.05);self.responses=[];self.states=[]
    def tearDown(self):self.service.close();self.temp.cleanup()
    def poll(self):
        responses,state=self.service.drain();self.responses.extend(responses)
        if state:self.states.append(state)
    def until(self,predicate,seconds=15):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.poll()
            if predicate():return
            time.sleep(.005)
        self.fail('Trace consumer timeout: '+str(self.service.stats()))
    def command(self,action,**payload):
        identity=self.service.submit(action,**payload)
        self.until(lambda:any(r['id']==identity for r in self.responses))
        result=next(r for r in self.responses if r['id']==identity)
        self.assertNotIn('error',result,result);return result.get('value')
    def start(self,source):
        run=uuid.uuid4().hex
        self.command('start',source=source,path=str(self.root/'dirty.py'),root=str(self.root),interpreter=sys.executable,
            run_id=run,context={'document_id':uuid.uuid4().hex,'revision':2,'arguments':[]})
        return run
    def finished(self):self.until(lambda:any(s['status'] in ('completed','error','cancelled') for s in self.states))

    def test_constructor_has_no_consumer_thread_or_worker(self):
        self.assertFalse(self.service.stats()['thread']);self.assertEqual(self.service.stats()['worker']['threads'],0)

    def test_real_run_pages_selection_stack_search_and_source_are_detached(self):
        run=self.start('def f(v):\n result=v*2\n return result\nx=f(3)\nprint(x)\n');self.finished()
        state=self.states[-1];self.assertEqual(state['status'],'completed',state);self.assertIn('6',state['stdout'])
        page=self.command('page',run_id=run,start=0);self.assertEqual(len(page['rows']),state['count'])
        found=self.command('search',run_id=run,query='f');self.assertTrue(found)
        view=self.command('select',run_id=run,index=found[-1]);self.assertEqual(view['event']['function'],'f')
        self.assertEqual(len(view['stack']),2)
        parent=self.command('select',run_id=run,index=found[-1],frame_id=view['stack'][1]['frame_id'])
        self.assertEqual(parent['event']['function'],'<module>')
        source=self.command('source',run_id=run,path='dirty.py');self.assertIn('def f',source['source'])
        self.assertEqual(sum(self.command('hotspots',run_id=run,path='dirty.py').values()),sum(r['event']=='line' for r in page['rows']))

    def test_late_old_run_requests_do_not_read_new_history(self):
        first=self.start('x=1');self.finished();self.states.clear();second=self.start('y=2');self.finished()
        identity=self.service.submit('page',run_id=first,start=0)
        self.until(lambda:any(r['id']==identity for r in self.responses))
        result=next(r for r in self.responses if r['id']==identity);self.assertIn('error',result)
        self.assertTrue(self.command('page',run_id=second,start=0)['rows'])

    def test_two_parallel_services_keep_run_ids_and_histories_separate(self):
        other=TraceService(idle_seconds=.05);responses=[];states=[]
        try:
            first=self.start('first_marker=111\nimport time\ntime.sleep(.25)\n')
            second=uuid.uuid4().hex;identity=other.submit('start',source='second_marker=222\nimport time\ntime.sleep(.25)\n',path=str(self.root/'other.py'),root=str(self.root),interpreter=sys.executable,run_id=second,context={'document_id':uuid.uuid4().hex,'revision':1,'arguments':[]})
            end=time.monotonic()+15
            while time.monotonic()<end:
                self.poll();r,s=other.drain();responses.extend(r)
                if s:states.append(s)
                if any(x['status'] in ('completed','error','cancelled') for x in self.states) and any(x['status'] in ('completed','error','cancelled') for x in states):break
                time.sleep(.005)
            self.assertTrue(any(r['id']==identity and 'error' not in r for r in responses));self.assertEqual(self.states[-1]['run_id'],first);self.assertEqual(states[-1]['run_id'],second)
            first_rows=self.command('page',run_id=first,start=0)['rows']
            page_id=other.submit('page',run_id=second,start=0);end=time.monotonic()+5;result=None
            while time.monotonic()<end and result is None:
                rows,state=other.drain();result=next((row for row in rows if row['id']==page_id),None);time.sleep(.005)
            self.assertIsNotNone(result);self.assertNotIn('error',result);self.assertTrue(first_rows);self.assertTrue(result['value']['rows'])
            self.assertEqual({row['path'] for row in first_rows},{'dirty.py'});self.assertEqual({row['path'] for row in result['value']['rows']},{'other.py'})
        finally:other.close()

    def test_recursion_500_stops_at_frame_limit_without_store_stack_overflow(self):
        run=self.start('import sys\nsys.setrecursionlimit(2000)\ndef dive(n):\n return n if n==500 else dive(n+1)\nanswer=dive(0)\nprint("done",answer)\n');self.finished()
        state=self.states[-1];self.assertEqual(state['status'],'completed',state);self.assertTrue(state['partial']);self.assertEqual(state['reason'],'frames');self.assertIn('done 500',state['stdout'])
        view=self.command('select',run_id=run,index=state['count']-1);self.assertLessEqual(len(view['stack']),256);self.assertGreater(len(view['stack']),200)

    def test_cancel_sleep_then_clear_releases_history_and_ownership(self):
        run=self.start('import time\nfor i in range(30):\n x=i\ntime.sleep(60)\n')
        self.until(lambda:any(s['count']>=32 for s in self.states));self.command('cancel');self.finished()
        self.assertEqual(self.states[-1]['status'],'cancelled');self.assertTrue(self.states[-1]['partial'])
        self.assertTrue(self.command('page',run_id=run,start=0)['rows'])
        self.command('clear');self.until(lambda:not self.service.stats()['thread'])
        self.assertEqual(self.service.stats()['worker']['active'],0)

    def test_idle_consumer_exits_and_restarts_for_replay_without_new_execution(self):
        run=self.start('x=1');self.finished();self.until(lambda:not self.service.stats()['thread'])
        self.assertEqual(self.service.stats()['worker']['threads'],0)
        self.assertEqual(self.command('select',run_id=run,index=0)['index'],0)

    def test_archive_import_export_does_not_rerun_and_preserves_context(self):
        sentinel=self.root/'once';run=self.start('open("once","w").write("first")\nx=1\n');self.finished()
        archive=self.root/'saved.eidtrace';self.command('save',path=str(archive),allow_private=True)
        sentinel.write_text('unchanged');self.command('clear');self.command('import',path=str(archive))
        self.assertEqual(self.states[-1]['status'],'loaded');self.assertEqual(self.states[-1]['run_id'],run)
        self.command('select',run_id=run,index=0);self.assertEqual(sentinel.read_text(),'unchanged')

    def test_imported_project_module_source_is_snapshotted_and_survives_archive(self):
        helper=self.root/'helper_snapshot.py';helper.write_text('def answer():\n    value=42\n    return value\n',encoding='utf-8')
        run=self.start('from helper_snapshot import answer\nx=answer()\n');self.finished()
        captured=self.command('source',run_id=run,path='helper_snapshot.py')
        self.assertEqual(captured['source'],helper.read_text(encoding='utf-8'))
        archive=self.root/'modules.eidtrace';self.command('save',path=str(archive),allow_private=True)
        helper.write_text('raise RuntimeError("new disk contents")\n',encoding='utf-8')
        self.command('clear');self.command('import',path=str(archive));loaded=self.states[-1]['run_id']
        self.assertIn('value=42',self.command('source',run_id=loaded,path='helper_snapshot.py')['source'])

    def test_result_slots_bound_undrained_command_queue_and_close_rejects_requests(self):
        for _ in range(16):self.service.submit('clear')
        with self.assertRaises(TraceBusy):self.service.submit('clear')
        self.until(lambda:len(self.responses)==16);self.service.close()
        with self.assertRaises(RuntimeError):self.service.submit('clear')


if __name__=='__main__':unittest.main()
