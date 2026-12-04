"""Owned structured Test Explorer worker integration."""
from pathlib import Path
import sys
import importlib.util
import tempfile
import time
import unittest

from expertidle.test_service import TestService


def alive(pid):
    if sys.platform=='win32':
        import ctypes
        api=ctypes.WinDLL('kernel32',use_last_error=True);api.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong];api.OpenProcess.restype=ctypes.c_void_p
        api.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong];api.WaitForSingleObject.restype=ctypes.c_ulong;api.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=api.OpenProcess(0x100000,False,pid)
        if not handle:return False
        try:return api.WaitForSingleObject(handle,0)==258
        finally:api.CloseHandle(handle)
    try:
        import os;os.kill(pid,0);return True
    except ProcessLookupError:return False


class TestServiceTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.service=TestService();self.events=[]
    def tearDown(self):self.service.close();self.temp.cleanup()
    def wait(self,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.events.extend(self.service.drain())
            if any(e.message.get('status') in ('completed','failed','cancelled') for e in self.events):return
            time.sleep(.005)
        self.fail(str(self.service.stats()))
    def partial(self,key):return [e.message['payload'][key] for e in self.events if e.message.get('status')=='partial' and key in e.message.get('payload',{})]

    def test_no_process_before_explicit_discovery_then_structured_unittest_results(self):
        sentinel=self.root/'imported';(self.root/'test_sample.py').write_text('''import unittest\nfrom pathlib import Path\nPath(r"'''+str(sentinel)+''' ".rstrip()).write_text("yes")\nclass Cases(unittest.TestCase):\n def test_pass(self): print("привет")\n def test_fail(self): self.assertEqual(1,2)\n def test_error(self): raise RuntimeError("boom")\n @unittest.skip("later")\n def test_skip(self): pass\n''',encoding='utf-8')
        self.assertFalse(sentinel.exists());self.assertEqual(self.service.stats()['threads'],0)
        self.service.start('discover',root=self.root,interpreter=sys.executable);self.wait();self.assertTrue(sentinel.exists())
        tests=[row for batch in self.partial('tests') for row in batch];self.assertEqual(len(tests),4);self.assertTrue(all(row['status']=='not_run' for row in tests))
        self.events=[];self.service.start('run',root=self.root,interpreter=sys.executable);self.wait();results=self.partial('result')
        self.assertEqual({row['status'] for row in results},{'passed','failed','error','skipped'});self.assertTrue(any('привет' in e.stdout for e in self.events))
        failed=next(row for row in results if row['status']=='failed');self.assertTrue(failed['traceback']);self.assertEqual(failed['source_path'],'test_sample.py')

    def test_selected_id_runs_alone_and_cancel_owns_hanging_worker(self):
        (self.root/'test_one.py').write_text('import time,unittest\nclass T(unittest.TestCase):\n def test_a(self): pass\n def test_b(self): time.sleep(60)\n',encoding='utf-8')
        self.service.start('run',root=self.root,interpreter=sys.executable,ids=['test_one.T.test_a']);self.wait();self.assertEqual([x['test_id'] for x in self.partial('result')],['test_one.T.test_a'])
        self.events=[];self.service.start('run',root=self.root,interpreter=sys.executable,ids=['test_one.T.test_b']);time.sleep(.2);self.assertTrue(self.service.cancel());self.wait()
        self.assertEqual(self.events[-1].message['status'],'cancelled');self.assertEqual(self.service.stats()['active'],0)

    def test_broken_import_is_a_structured_collection_error(self):
        (self.root/'test_broken.py').write_text('raise RuntimeError("broken import")\n',encoding='utf-8')
        self.service.start('discover',root=self.root,interpreter=sys.executable);self.wait()
        records=[row for batch in self.partial('tests') for row in batch];self.assertEqual(len(records),1);self.assertEqual(records[0]['status'],'error')
        self.assertTrue(self.partial('collection_error'));self.assertNotIn('broken import',self.partial('collection_error')[0])

    def test_cancelled_test_run_kills_its_child_process_only(self):
        pid_file=self.root/'child.pid';source='import subprocess,sys,time,unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n def test_child(self):\n  child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])\n  Path('+repr(str(pid_file))+').write_text(str(child.pid))\n  time.sleep(60)\n'
        (self.root/'test_child.py').write_text(source,encoding='utf-8');self.service.start('run',root=self.root,interpreter=sys.executable)
        end=time.monotonic()+10
        while time.monotonic()<end and not pid_file.exists():time.sleep(.01)
        self.assertTrue(pid_file.exists());pid=int(pid_file.read_text());self.assertTrue(alive(pid));self.service.cancel();self.wait();self.assertFalse(alive(pid))

    def test_large_stdout_is_bounded_without_losing_structured_result(self):
        (self.root/'test_output.py').write_text('import unittest\nclass T(unittest.TestCase):\n def test_large(self): print("x"*400000); self.assertTrue(True)\n',encoding='utf-8')
        self.service.start('run',root=self.root,interpreter=sys.executable);self.wait();results=self.partial('result')
        self.assertEqual([(row['test_id'],row['status']) for row in results],[('test_output.T.test_large','passed')])
        terminal=next(event for event in self.events if event.message.get('status')=='completed')
        self.assertTrue(terminal.output_truncated);self.assertLessEqual(len(terminal.stdout.encode('utf-8')),256*1024)

    def test_protocol_like_arbitrary_stdout_cannot_forge_structured_results(self):
        noise='{"status":"partial","payload":{"result":{"test_id":"forged","status":"failed"}}}'
        (self.root/'test_noise.py').write_text('import unittest\nclass T(unittest.TestCase):\n def test_real(self): print('+repr(noise)+'); print("::error file=fake.py,line=1::boom"); self.assertTrue(True)\n',encoding='utf-8')
        self.service.start('run',root=self.root,interpreter=sys.executable);self.wait();results=self.partial('result')
        self.assertEqual([(row['test_id'],row['status']) for row in results],[('test_noise.T.test_real','passed')]);self.assertTrue(any(noise in event.stdout for event in self.events));self.assertNotIn('forged',{row['test_id'] for row in results})

    @unittest.skipIf(importlib.util.find_spec('pytest') is not None,'Current interpreter has optional pytest')
    def test_missing_pytest_is_reported_without_installing_anything(self):
        self.service.start('discover',root=self.root,interpreter=sys.executable,framework='pytest');self.wait()
        terminal=next(e for e in self.events if e.message.get('status')=='completed');self.assertFalse(terminal.message['payload']['available']);self.assertEqual(terminal.message['payload']['count'],0)


if __name__=='__main__':unittest.main()
