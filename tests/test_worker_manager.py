"""Real subprocess IPC, backpressure, stale results and process-tree cleanup."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from expertidle.worker_manager import WorkerManager, WorkerLimits, WorkerBusy

ROOT = Path(__file__).resolve().parents[1]
TERMINAL = ('completed', 'failed', 'cancelled')

FIXTURE = '''
import sys
sys.path.insert(0, ROOT)
import os, subprocess, time
from pathlib import Path
from expertidle.worker_runtime import run_worker
from expertidle.worker_protocol import response, write_message
def handle(message, channel):
    p=message['payload'];mode=p.get('mode','echo')
    if mode=='wait':
        channel.send('progress',{'ready':True})
        time.sleep(p.get('seconds',30))
    elif mode=='flood':
        os.write(1,b'{"status":"completed","payload":{"forged":true}}\\n')
        for _ in range(512):sys.stdout.buffer.write(b'x'*8192)
        sys.stdout.buffer.write('TAIL Привет'.encode());sys.stdout.flush()
        sys.stderr.write('stderr 🐟');sys.stderr.flush()
    elif mode=='partial':
        for i in range(p['count']):channel.send('partial',{'index':i})
    elif mode=='progress':
        for i in range(500):channel.send('progress',{'index':i})
    elif mode=='wrong_context':
        wrong=response(message,'completed');wrong['revision']+=1
        write_message(channel.writer,wrong)
        time.sleep(30)
    elif mode=='oversize':
        channel.writer.write(b'\\xff'*4);channel.writer.flush();time.sleep(30)
    elif mode=='child':
        child=subprocess.Popen([sys.executable,'-u','-c','import time;time.sleep(60)'])
        Path(p['pid_file']).write_text(str(child.pid))
        channel.send('progress',{'child_pid':child.pid})
        if not p.get('exit_parent'):time.sleep(60)
    elif mode in ('detached_child','double_fork'):
        if mode=='detached_child':
            child=subprocess.Popen([sys.executable,'-u','-c',
                'import os,time;from pathlib import Path;Path('+repr(p['pid_file'])+').write_text(str(os.getpid()));time.sleep(60)'],
                start_new_session=True)
        else:
            source="""import os,time\nfrom pathlib import Path\nif os.fork():os._exit(0)\nos.setsid()\nif os.fork():os._exit(0)\nPath(%r).write_text(str(os.getpid()))\ntime.sleep(60)\n"""%p['pid_file']
            child=subprocess.Popen([sys.executable,'-u','-c',source])
        deadline=time.monotonic()+3
        while not Path(p['pid_file']).exists() and time.monotonic()<deadline:time.sleep(.01)
        child_pid=int(Path(p['pid_file']).read_text())
        channel.send('progress',{'child_pid':child_pid})
        if not p.get('exit_parent'):time.sleep(60)
    elif mode=='error':raise ValueError('private-error-text')
    elif mode=='exit':os._exit(7)
    elif mode=='terminal_then_hang':
        channel.send('completed',{'premature':True});time.sleep(60)
    elif mode=='credentials':
        return {'token': 'EXPERTIDLE_WORK_TOKEN' in os.environ,
                'session': 'EXPERTIDLE_WORK_SESSION' in os.environ,
                'other': 'EXPERTIDLE_SESSION_TOKEN' in os.environ}
    return {'echo':p,'pid':os.getpid()}
raise SystemExit(run_worker(handle))
'''


def alive(pid):
    if os.name == 'nt':
        import ctypes
        api=ctypes.WinDLL('kernel32',use_last_error=True)
        api.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
        api.OpenProcess.restype=ctypes.c_void_p
        api.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
        api.WaitForSingleObject.restype=ctypes.c_ulong
        api.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=api.OpenProcess(0x100000,False,pid)
        if not handle:return False
        try:return api.WaitForSingleObject(handle,0)==258
        finally:api.CloseHandle(handle)
    try:
        stat=Path(f'/proc/{pid}/stat')
        if stat.exists() and stat.read_text().rsplit(')',1)[1].split()[0]=='Z':return False
        os.kill(pid,0);return True
    except ProcessLookupError:return False


class WorkerManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE workers тест ')
        self.root=Path(self.temp.name)
        self.entry=self.root/'fixture worker.py'
        self.entry.write_text('ROOT='+repr(str(ROOT))+'\n'+FIXTURE,encoding='utf-8')
        self.managers=[];self.events=[]

    def tearDown(self):
        for manager in self.managers:manager.close()
        self.temp.cleanup()

    def manager(self, **kwargs):
        kwargs.setdefault('worker_entry',self.entry)
        manager=WorkerManager(**kwargs);self.managers.append(manager);return manager

    def submit(self,manager,mode='echo',**kwargs):
        payload=kwargs.pop('payload',{'mode':mode})
        return manager.submit('test.fixture',payload,project_id='fixture',cwd=self.root,**kwargs)

    def wait(self, manager, predicate, timeout=10):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.events.extend(manager.drain())
            matches=[e for e in self.events if predicate(e)]
            if matches:return matches[-1]
            time.sleep(.01)
        self.fail('Timed out waiting for actual worker event: '+str(manager.stats()))

    def terminal(self,manager,identity,timeout=10):
        return self.wait(manager,lambda e:e.message['request_id']==identity and e.message['status'] in TERMINAL,timeout)

    def test_constructor_has_no_threads_or_processes(self):
        before=set(threading.enumerate());manager=self.manager()
        self.assertEqual(set(threading.enumerate()),before)
        self.assertEqual(manager.stats()['active'],0);self.assertEqual(manager.stats()['threads'],0)

    def test_slow_spawn_does_not_block_drain_or_cancellation(self):
        from expertidle.process_owner import spawn_owned
        manager=self.manager();entered=threading.Event();release=threading.Event();returned=threading.Event()
        processes=[]
        def delayed(*args,**kwargs):
            entered.set();release.wait(3)
            process=spawn_owned(*args,**kwargs);processes.append(process);return process
        def read_results():
            manager.drain();returned.set()
        with patch('expertidle.process_owner.spawn_owned',side_effect=delayed):
            identity=self.submit(manager)
            self.assertTrue(entered.wait(3))
            reader=threading.Thread(target=read_results);reader.start()
            try:
                self.assertTrue(returned.wait(.5), 'Result drain waited for OS process creation.')
                self.assertTrue(manager.cancel(identity))
            finally:
                release.set();reader.join(3)
            event=self.terminal(manager,identity)
            self.assertEqual(event.message['status'],'cancelled')
        self.assertEqual(len(processes),1)
        self.assertIsNotNone(processes[0].poll())

    def test_import_does_not_load_heavy_dependencies(self):
        code='import sys,threading;sys.path.insert(0,'+repr(str(ROOT))+');import expertidle.worker_manager;assert not any(n in sys.modules for n in ("PySide6","jedi","debugpy"));assert len(threading.enumerate())==1'
        result=subprocess.run([sys.executable,'-I','-X','utf8','-c',code],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr.decode('utf-8','replace'))

    def test_real_probe_uses_selected_interpreter_and_cleans_up(self):
        manager=self.manager(worker_entry=ROOT/'expertidle/worker_runtime.py')
        identity=manager.submit('worker.probe',project_id='probe',interpreter=sys.executable)
        event=self.terminal(manager,identity)
        self.assertEqual(event.message['status'],'completed')
        self.assertEqual(event.message['payload']['executable'],sys.executable)
        manager.close()
        self.assertEqual(manager.stats()['active'],0);self.assertEqual(manager.stats()['threads'],0)
        self.assertEqual(manager.stats()['retained'],0)

    def test_request_snapshot_and_context(self):
        manager=self.manager();payload={'mode':'echo','value':'before'};document=uuid.uuid4().hex
        identity=self.submit(manager,payload=payload,document_id=document,revision=9)
        payload['value']='after'
        event=self.terminal(manager,identity)
        self.assertEqual(event.message['payload']['echo']['value'],'before')
        self.assertEqual(event.message['document_id'],document);self.assertEqual(event.message['revision'],9)

    def test_stdout_is_not_a_control_channel_and_tail_is_bounded(self):
        manager=self.manager(limits=WorkerLimits(output_bytes_per_stream=1024))
        event=self.terminal(manager,self.submit(manager,'flood'))
        self.assertEqual(event.message['status'],'completed')
        self.assertNotIn('forged',event.message['payload'])
        self.assertTrue(event.output_truncated);self.assertLessEqual(len(event.stdout.encode()),1030)
        self.assertTrue(event.stdout.endswith('TAIL Привет'));self.assertEqual(event.stderr,'stderr 🐟')

    def test_partial_data_backpressure_does_not_drop_batches(self):
        manager=self.manager(limits=WorkerLimits(max_partial_results=2))
        identity=self.submit(manager,payload={'mode':'partial','count':50})
        end=time.monotonic()+5
        while manager.stats()['partial']<2 and time.monotonic()<end:time.sleep(.01)
        self.assertEqual(manager.stats()['partial'],2)
        time.sleep(.1);self.assertEqual(manager.stats()['partial'],2)
        event=self.terminal(manager,identity)
        self.assertEqual(event.message['status'],'completed')
        self.assertEqual([e.message['payload']['index'] for e in self.events if e.message['status']=='partial'],list(range(50)))

    def test_running_latest_wins_is_stale_and_cancelled(self):
        manager=self.manager(limits=WorkerLimits(max_workers=1))
        old=self.submit(manager,'wait',latest_key='document-analysis')
        self.wait(manager,lambda e:e.message['request_id']==old and e.message['status']=='progress')
        new=self.submit(manager,latest_key='document-analysis')
        previous=self.terminal(manager,old);current=self.terminal(manager,new)
        self.assertEqual(previous.message['status'],'cancelled');self.assertTrue(previous.stale)
        self.assertEqual(previous.message['payload']['reason'],'STALE');self.assertFalse(current.stale)

    def test_completed_but_undrained_result_is_marked_stale(self):
        manager=self.manager();old=self.submit(manager,latest_key='document')
        end=time.monotonic()+5
        while not manager.stats()['terminal'] and time.monotonic()<end:time.sleep(.01)
        new=self.submit(manager,latest_key='document')
        self.assertTrue(self.terminal(manager,old).stale)
        self.assertFalse(self.terminal(manager,new).stale)

    def test_document_invalidation_cancels_only_that_document(self):
        manager=self.manager();doc=uuid.uuid4().hex
        old=self.submit(manager,'wait',document_id=doc)
        other=self.submit(manager)
        manager.invalidate(document_id=doc)
        self.assertTrue(self.terminal(manager,old).stale)
        self.assertEqual(self.terminal(manager,other).message['status'],'completed')

    def test_queue_overload_and_pending_cancellation(self):
        manager=self.manager(limits=WorkerLimits(max_workers=1,max_tasks=1))
        running=self.submit(manager,'wait')
        queued=self.submit(manager)
        with self.assertRaises(WorkerBusy):self.submit(manager)
        self.assertTrue(manager.cancel(queued))
        self.assertEqual(self.terminal(manager,queued).message['status'],'cancelled')
        manager.cancel(running);self.terminal(manager,running)

    def test_terminal_slots_are_reserved_until_drain(self):
        manager=self.manager(limits=WorkerLimits(max_results=1))
        identity=self.submit(manager)
        end=time.monotonic()+5
        while not manager.stats()['terminal'] and time.monotonic()<end:time.sleep(.01)
        with self.assertRaises(WorkerBusy):self.submit(manager)
        self.assertEqual(self.terminal(manager,identity).message['status'],'completed')
        self.assertEqual(self.terminal(manager,self.submit(manager)).message['status'],'completed')

    def test_deadline_terminates_real_execution(self):
        manager=self.manager();start=time.monotonic()
        event=self.terminal(manager,self.submit(manager,'wait',timeout=1))
        self.assertEqual(event.message['error']['code'],'TIMEOUT');self.assertLess(time.monotonic()-start,4)
        self.assertEqual(manager.stats()['active'],0)

    def test_terminal_message_does_not_allow_a_lingering_worker(self):
        manager=self.manager()
        event=self.terminal(manager,self.submit(manager,'terminal_then_hang',timeout=1))
        self.assertEqual(event.message['status'],'failed');self.assertEqual(event.message['error']['code'],'TIMEOUT')

    def test_wrong_context_is_rejected(self):
        manager=self.manager();event=self.terminal(manager,self.submit(manager,'wrong_context'))
        self.assertEqual(event.message['error']['code'],'CONTEXT_MISMATCH')

    def test_oversized_frame_is_rejected(self):
        manager=self.manager();event=self.terminal(manager,self.submit(manager,'oversize'))
        self.assertEqual(event.message['error']['code'],'TOO_LARGE')

    def test_worker_credentials_are_not_in_execution_environment(self):
        manager=self.manager();event=self.terminal(manager,self.submit(manager,'credentials'))
        self.assertEqual(event.message['payload'],{'token':False,'session':False,'other':False})

    def test_errors_do_not_stringify_user_exceptions(self):
        manager=self.manager();event=self.terminal(manager,self.submit(manager,'error'))
        self.assertEqual(event.message['error']['code'],'OPERATION_FAILED')
        self.assertNotIn('private-error-text',event.message['error']['message'])

    def test_process_exit_without_terminal_result_fails(self):
        manager=self.manager();event=self.terminal(manager,self.submit(manager,'exit'))
        self.assertEqual(event.message['status'],'failed');self.assertEqual(event.message['error']['code'],'WORKER_EXIT')

    def test_protocol_negotiation_failure_is_typed(self):
        prefix='''
import expertidle.worker_runtime as runtime
original_request=runtime.request
def unsupported(kind,**kwargs):
    if kind=='worker.hello':kwargs['payload']['protocols']=['eid-work-0']
    return original_request(kind,**kwargs)
runtime.request=unsupported
'''
        self.entry.write_text('ROOT='+repr(str(ROOT))+'\n'+FIXTURE.replace('raise SystemExit(run_worker(handle))',prefix+'\nraise SystemExit(run_worker(handle))'),encoding='utf-8')
        manager=self.manager();event=self.terminal(manager,self.submit(manager))
        self.assertEqual(event.message['error']['code'],'UNSUPPORTED_PROTOCOL')

    def test_invalid_connection_cannot_replace_authenticated_worker(self):
        prefix='''
import socket
from expertidle.worker_protocol import request
with socket.create_connection(('127.0.0.1',int(sys.argv[-1]))) as rogue:
    with rogue.makefile('wb',buffering=0) as writer:
        write_message(writer,request('worker.hello',session_id=os.environ['EXPERTIDLE_WORK_SESSION'],project_id='rogue',payload={'token':'wrong','protocols':['eid-work-1']}))
'''
        self.entry.write_text('ROOT='+repr(str(ROOT))+'\n'+FIXTURE.replace('raise SystemExit(run_worker(handle))',prefix+'\nraise SystemExit(run_worker(handle))'),encoding='utf-8')
        manager=self.manager();event=self.terminal(manager,self.submit(manager))
        self.assertEqual(event.message['status'],'completed')

    def test_cancel_kills_descendants_but_not_other_python(self):
        manager=self.manager();pid_file=self.root/'child.pid'
        other=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])
        try:
            identity=self.submit(manager,payload={'mode':'child','pid_file':str(pid_file)})
            self.wait(manager,lambda e:'child_pid' in e.message['payload'])
            child=int(pid_file.read_text());self.assertTrue(alive(child))
            manager.cancel(identity);event=self.terminal(manager,identity)
            self.assertEqual(event.message['status'],'cancelled');self.assertFalse(alive(child))
            self.assertIsNone(other.poll())
        finally:other.kill();other.wait()

    def test_normal_completion_removes_descendant_holding_output_pipe(self):
        manager=self.manager();pid_file=self.root/'child.pid'
        identity=self.submit(manager,payload={'mode':'child','pid_file':str(pid_file),'exit_parent':True})
        event=self.terminal(manager,identity)
        self.assertEqual(event.message['status'],'completed');self.assertFalse(alive(int(pid_file.read_text())))

    def test_repeated_cancel_is_a_barrier_for_actual_owned_descendant_exit(self):
        manager=self.manager()
        for iteration in range(12):
            pid_file=self.root/f'child-{iteration}.pid'
            identity=self.submit(manager,payload={'mode':'child','pid_file':str(pid_file)})
            self.wait(manager,lambda e:e.message['request_id']==identity and 'child_pid' in e.message['payload'])
            child=int(pid_file.read_text());manager.cancel(identity)
            event=self.terminal(manager,identity)
            self.assertEqual(event.message['status'],'cancelled')
            self.assertFalse(alive(child),'Terminal cancellation preceded descendant exit')

    @unittest.skipUnless(sys.platform.startswith('linux'),'Linux subreaper and pidfd ownership')
    def test_cancel_kills_new_session_and_double_fork_descendants(self):
        manager=self.manager()
        for mode in ('detached_child','double_fork'):
            with self.subTest(mode=mode):
                pid_file=self.root/f'{mode}.pid'
                identity=self.submit(manager,payload={'mode':mode,'pid_file':str(pid_file)})
                self.wait(manager,lambda e:e.message['request_id']==identity and 'child_pid' in e.message['payload'])
                child=int(pid_file.read_text());self.assertTrue(alive(child))
                manager.cancel(identity);event=self.terminal(manager,identity)
                self.assertEqual(event.message['status'],'cancelled');self.assertFalse(alive(child))

    @unittest.skipUnless(sys.platform.startswith('linux'),'Linux subreaper and pidfd ownership')
    def test_normal_exit_cleans_detached_descendant_before_completion(self):
        manager=self.manager();pid_file=self.root/'detached-exit.pid'
        identity=self.submit(manager,payload={'mode':'detached_child','pid_file':str(pid_file),'exit_parent':True})
        event=self.terminal(manager,identity)
        self.assertEqual(event.message['status'],'completed')
        self.assertFalse(alive(int(pid_file.read_text())))

    def test_close_cancels_running_and_queued_jobs(self):
        manager=self.manager(limits=WorkerLimits(max_workers=1))
        identities=[self.submit(manager,'wait') for _ in range(3)]
        manager.close();events=manager.drain()
        self.assertEqual({e.message['request_id'] for e in events if e.message['status']=='cancelled'},set(identities))
        self.assertEqual(manager.stats()['threads'],0);self.assertEqual(manager.stats()['active'],0)
        with self.assertRaises(RuntimeError):self.submit(manager)


if __name__=='__main__':unittest.main()
