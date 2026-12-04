"""0.3 core checks. No GUI, no network, no Computer Use."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from expertidle.documents import Document,selection_source,comment_text,indent_text,scan_project
from expertidle.recovery import RecoveryStore,SnapshotService,InstanceLock
from expertidle.inspection import Inspector,preview
from expertidle.analysis_worker import analyze,diagnose
from expertidle.analysis_service import AnalysisService
from expertidle.storage import Settings,FileChangedError,TextFile
from expertidle.syntax import spans,qt_offset,python_offset
from expertidle.terminal_screen import Screen
from expertidle.processes import ProcessSession
from expertidle.gitservice import GitService,parse_status


class DocumentsTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_dirty_and_save(self):
        d=Document(text='привет');self.assertTrue(d.dirty);d.save(self.root/'name.txt');self.assertFalse(d.dirty)
    def test_recovery_unsaved_document(self):
        d=Document(text='x=42',cursor=3,pinned=True);r=Document.restore(d.snapshot());self.assertEqual(r.text,d.text);self.assertEqual(r.identity,d.identity);self.assertTrue(r.dirty);self.assertTrue(r.pinned)
    def test_recovery_disk_conflict_detaches(self):
        p=self.root/'a.py';p.write_text('x=1');d=Document.load(p);d.text='x=2';snap=d.snapshot();p.write_text('external=3')
        r=Document.restore(snap);self.assertIsNone(r.file.path);self.assertEqual(r.recovery_origin,str(p));self.assertEqual(p.read_text(),'external=3');self.assertEqual(r.text,'x=2')
    def test_recovery_deleted_file_detaches(self):
        p=self.root/'a.py';p.write_text('x=1');d=Document.load(p);p.unlink();self.assertIsNone(Document.restore(d.snapshot()).file.path)
    def test_unapproved_recovery_path_never_reopens_disk(self):
        data={'path':'~/secret.txt','text':'snapshot text','saved_text':'snapshot text','dirty':False}
        with patch.object(TextFile,'load',side_effect=AssertionError('unapproved disk read')):
            restored=Document.restore(data,reopen=True)
        self.assertIsNone(restored.file.path);self.assertEqual(restored.text,'snapshot text');self.assertEqual(restored.recovery_origin,'~/secret.txt')
    def test_approved_clean_recovery_refreshes_from_disk(self):
        p=self.root/'a.py';p.write_text('old=1');data=Document.load(p).snapshot();p.write_text('new=2')
        restored=Document.restore(data,reopen=True,path_approved=True)
        self.assertEqual(restored.text,'new=2');self.assertEqual(restored.file.path,p);self.assertFalse(restored.dirty)
    def test_save_conflict_never_silent(self):
        p=self.root/'a.py';p.write_text('x=1');d=Document.load(p);p.write_text('x=3')
        with self.assertRaises(FileChangedError):d.save()
    def test_selection_indent_and_line_mapping(self):self.assertEqual(selection_source('    x=1\n    y=2',4),'\n\n\nx=1\ny=2')
    def test_comment_roundtrip(self):
        text='    x=1\n    y=2\n';self.assertEqual(comment_text(comment_text(text)),text)
    def test_indent_roundtrip(self):
        text='x=1\ny=2';self.assertEqual(indent_text(indent_text(text),True),text)
    def test_scan_bounds_and_hidden(self):
        (self.root/'.git').mkdir();(self.root/'.git'/'bad.py').write_text('');(self.root/'a.py').write_text('');(self.root/'b.py').write_text('')
        files,limited=scan_project(self.root,1);self.assertEqual(len(files),1);self.assertTrue(limited)
        files,limited=scan_project(self.root);self.assertEqual([p.name for p in files],['a.py','b.py']);self.assertFalse(limited)
    def test_scan_stops_streaming_oversized_directory(self):
        seen=[]
        class Entry:
            def __init__(self,index):self.name=f'{index}.tmp'
            def is_symlink(self):return False
            def is_dir(self,follow_symlinks=False):return False
        class Listing:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def __iter__(self):
                for index in range(5):seen.append(index);yield Entry(index)
        with patch('expertidle.documents._SCAN_DIRECTORY_ENTRY_LIMIT',2),patch('expertidle.documents.os.scandir',return_value=Listing()):
            files,limited=scan_project(self.root)
        self.assertEqual(files,[]);self.assertTrue(limited);self.assertEqual(seen,[0,1,2])
    def test_scan_cancellation_precedes_enumeration(self):
        with patch('expertidle.documents.os.scandir') as scandir:
            self.assertEqual(scan_project(self.root,cancelled=lambda:True),([],True));scandir.assert_not_called()
    def test_mutable_settings_are_not_shared(self):
        a=Settings(self.root/'a');b=Settings(self.root/'b');a.data['watches'].append('x');self.assertEqual(b.data['watches'],[])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.store=RecoveryStore(self.root)
        self.outside_temp=tempfile.TemporaryDirectory();self.outside=Path(self.outside_temp.name)
    def tearDown(self):self.store.close();self.temp.cleanup();self.outside_temp.cleanup()
    def symlink(self,target,link,*,directory=False):
        try:link.symlink_to(target,target_is_directory=directory)
        except (NotImplementedError,OSError) as exc:self.skipTest('symlinks unavailable: '+str(exc))
    def test_snapshot_roundtrip(self):
        docs=[Document(text='print("Привет 🐍")').snapshot()];self.store.save(docs);self.assertEqual(self.store.load()['documents'],docs)
    def test_corrupt_current_recovers_previous(self):
        self.store.save([{'text':'one'}]);self.store.save([{'text':'two'}]);(self.store.directory/'session.json').write_text('garbled');self.assertEqual(self.store.load()['documents'][0]['text'],'one')
    def test_checksum_rejects_tampering(self):
        self.store.save([{'text':'old'}]);p=self.store.directory/'session.json';data=json.loads(p.read_text());data['payload']['documents'][0]['text']='changed';p.write_text(json.dumps(data));self.assertIsNone(self.store.load());self.assertTrue(self.store.errors)
    def test_corrupt_file_is_not_promoted_to_previous(self):
        self.store.save([{'text':'one'}]);self.store.save([{'text':'two'}]);(self.store.directory/'session.json').write_text('bad');self.store.save([{'text':'three'}]);(self.store.directory/'session.json').write_text('bad');self.assertEqual(self.store.load()['documents'][0]['text'],'one')
    def test_recovery_directory_symlink_is_rejected(self):
        profile=self.root/'crafted';profile.mkdir();target=self.outside/'recovery';target.mkdir()
        self.symlink(target,profile/'recovery-v3',directory=True)
        with self.assertRaises(OSError):RecoveryStore(profile)
        self.assertEqual(list(target.iterdir()),[])
    def test_session_symlink_never_overwrites_target(self):
        target=self.outside/'victim';target.write_bytes(b'keep')
        self.symlink(target,self.store.directory/'session.json')
        with self.assertRaises(OSError):self.store.save([{'text':'new'}])
        self.assertEqual(target.read_bytes(),b'keep')
    def test_previous_symlink_never_overwrites_target(self):
        self.store.save([{'text':'one'}]);target=self.outside/'victim';target.write_bytes(b'keep')
        self.symlink(target,self.store.directory/'previous.json')
        with self.assertRaises(OSError):self.store.save([{'text':'two'}])
        self.assertEqual(target.read_bytes(),b'keep')
        self.assertEqual(self.store.load()['documents'][0]['text'],'one')
    def test_background_latest_snapshot(self):
        service=SnapshotService(self.store)
        try:
            for n in range(100):service.submit([{'text':str(n)}])
            service.flush();self.assertEqual(self.store.load()['documents'][0]['text'],'99')
        finally:service.close()
    def test_failed_snapshot_reported(self):
        service=SnapshotService(self.store)
        try:
            with patch.object(self.store,'save',side_effect=OSError('disk full')):
                service.submit([{'text':'x'}])
                with self.assertRaises(OSError):service.flush()
        finally:
            try:service.close()
            except OSError:
                with service.condition:service.closed=True;service.condition.notify_all()
    def test_two_profile_writers_blocked(self):
        lock=InstanceLock(self.root)
        try:
            with self.assertRaises(RuntimeError):InstanceLock(self.root)
        finally:lock.close()
        second=InstanceLock(self.root);second.close()
    def test_snapshot_count_bound(self):
        with self.assertRaises(ValueError):self.store.save([{'text':'x'}]*101)
    def test_load_count_bound_quarantines_current_and_uses_previous(self):
        self.store.save([{'text':'previous'}]);self.store.save([{'text':'current'}])
        payload={'schema':1,'version':'0.3.0','time':0,'active':0,'documents':[{'text':'x'}]*101}
        raw=self.store._encode(payload)
        wrapper={'payload':payload,'sha256':hashlib.sha256(raw).hexdigest()}
        current=self.store.directory/'session.json';current.write_bytes(self.store._encode(wrapper))
        self.assertEqual(self.store.load()['documents'][0]['text'],'previous')
        self.assertFalse(current.exists());self.assertEqual(len(list(self.store.directory.glob('session.invalid-*.json'))),1)
    def test_recovery_survives_process_exit(self):
        script='from expertidle.recovery import RecoveryStore;from pathlib import Path;import os;RecoveryStore(Path('+repr(str(self.root))+')).save([{"text":"survives crash"}]);os._exit(9)'
        process=subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[1]);self.assertEqual(process.returncode,9);self.assertEqual(self.store.load()['documents'][0]['text'],'survives crash')


class InspectionTests(unittest.TestCase):
    def test_no_user_repr(self):
        class Evil:
            def __repr__(self):raise AssertionError('repr called')
        self.assertEqual(preview(Evil()),'<Evil object>')
    def test_no_metaclass_property(self):
        class Meta(type):
            @property
            def __name__(cls):raise AssertionError('property called')
        class Evil(metaclass=Meta):pass
        self.assertEqual(preview(Evil()),'<Evil object>')
    def test_container_subclass_not_inspected(self):
        class Evil(list):
            def __len__(self):raise AssertionError()
            def __iter__(self):raise AssertionError()
        self.assertIsNone(Inspector().item('x',Evil())['handle'])
    def test_nested_and_pagination(self):
        i=Inspector();root=i.namespace({'x':list(range(205))})[0];first=i.children(root['handle']);self.assertEqual(len(first['items']),100);self.assertEqual(first['next'],100);self.assertEqual(i.children(root['handle'],200)['items'][-1]['value'],'204')
    def test_stale_handles(self):
        i=Inspector();h=i.namespace({'x':[1]})[0]['handle'];i.namespace({'y':[]});self.assertTrue(i.children(h)['stale'])
    def test_huge_integer(self):self.assertIn('bits',preview(2**10000))
    def test_namespace_bound_and_nonstring_keys(self):
        i=Inspector();data={str(n):n for n in range(1000)};data[3]=object();data['__hidden']=1;items=i.namespace(data);self.assertEqual(len(items),251)


class AnalysisTests(unittest.TestCase):
    def test_syntax_error(self):self.assertEqual(diagnose('def :')[0]['severity'],'error')
    def test_undefined_global_warning(self):self.assertEqual(diagnose('print(missing)')[0]['code'],'W101')
    def test_local_and_closure_not_false_global(self):self.assertEqual(diagnose('def f(x):\n    y=2\n    return lambda: x+y\n'),[])
    def test_no_execution(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'sentinel';source=f"open({str(path)!r}, 'w').write('bad')\n";diagnose(source);spans(source);self.assertFalse(path.exists())
    def test_jedi_member_completion(self):
        response=analyze({'action':'complete','source':'values = []\nvalues.ap','line':2,'column':9})
        self.assertIn('append',[x['name'] for x in response['items']])
    def test_passive_completion_never_probes_selected_interpreter(self):
        with tempfile.TemporaryDirectory() as d:
            executable=Path(d)/'python';executable.write_text('replaced')
            with patch('jedi.create_environment',side_effect=AssertionError('selected interpreter was probed')) as create:
                response=analyze({'action':'complete','source':'values = []\nvalues.ap','line':2,'column':9,'interpreter':str(executable)})
            create.assert_not_called();self.assertIn('append',[x['name'] for x in response['items']])
    def test_jedi_signature(self):
        response=analyze({'action':'signatures','source':'print(','line':1,'column':6});self.assertTrue(response['items'])
    def test_jedi_definition(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.py';source='def hello():\n    return 42\nhello()';p.write_text(source)
            response=analyze({'action':'goto','source':source,'path':str(p),'line':3,'column':3});self.assertEqual(response['items'][0]['line'],1)
    def test_unicode_offsets_roundtrip(self):
        text='Привет🐍x';self.assertEqual(qt_offset(text,7),8)
        for n in range(len(text)+1):self.assertEqual(python_offset(text,qt_offset(text,n)),n)
    def test_syntax_spans(self):
        values=spans('x=123\n# comment\nname="text"');self.assertEqual({x[-1] for x in values},{'number','comment','string'})
    def test_multiline_string_spans(self):self.assertIn([1,2,3,3,'string'],spans('x="""\na\n"""'))
    def test_analysis_service_actual_subprocess(self):
        service=AnalysisService()
        try:
            serial=service.request('diagnose','x=',editor='id',revision=3);deadline=time.monotonic()+8;results=[]
            while not results and time.monotonic()<deadline:results=service.drain();time.sleep(.02)
            self.assertTrue(results);self.assertEqual(results[0]['id'],serial);self.assertEqual(results[0]['revision'],3);self.assertEqual(results[0]['items'][0]['severity'],'error')
        finally:service.close()


class TerminalScreenTests(unittest.TestCase):
    def test_cr_overwrite(self):
        s=Screen();s.feed('hello\rworld');self.assertTrue(s.lines()[0].startswith('world'))
    def test_split_escape_and_color(self):
        s=Screen();s.feed('\x1b[38;2;121;');s.feed('223;255mX');self.assertEqual(s.grid[0][0].fg,'#79dfff')
    def test_cursor_and_erase(self):
        s=Screen();s.feed('hello\x1b[1;2H\x1b[K');self.assertEqual(s.lines()[0],'h')
    def test_alternate_screen_restored(self):
        s=Screen();s.feed('main\x1b[?1049hother\x1b[?1049l');self.assertTrue(s.lines()[0].startswith('main'))
    def test_bracketed_paste(self):
        s=Screen();s.feed('\x1b[?2004h');self.assertTrue(s.bracketed_paste);s.feed('\x1b[?2004l');self.assertFalse(s.bracketed_paste)
    def test_history_bounded(self):
        s=Screen(rows=5)
        for _ in range(1700):s.feed('x\r\n')
        self.assertEqual(len(s.history),1500)
    def test_wide_and_combining(self):
        s=Screen();s.feed('中a\u0301');self.assertEqual(s.grid[0][0].char,'中');self.assertEqual(s.grid[0][1].char,'');self.assertEqual(s.grid[0][2].char,'a\u0301')
    def test_osc_not_visible(self):
        s=Screen();s.feed('\x1b]0;TITLE\x07x');self.assertEqual(s.lines()[0],'x')


class ProcessTests(unittest.TestCase):
    def test_real_process_and_input(self):
        session=ProcessSession()
        try:
            session.start([sys.executable,'-u','-c','print("ready"); print(input())'],tty=False);session.write('Привет\n')
            events=[];deadline=time.monotonic()+6
            while time.monotonic()<deadline:
                events+=session.drain()
                if any(e['type']=='exit' for e in events):break
                time.sleep(.02)
            self.assertIn('Привет',''.join(e.get('text','') for e in events));self.assertTrue(any(e['type']=='exit' for e in events))
        finally:session.close()
    @unittest.skipIf(os.name=='nt','POSIX controlling terminal test')
    def test_real_pty_has_controlling_terminal(self):
        session=ProcessSession()
        try:
            session.start([sys.executable,'-c','import os;print(os.isatty(0));print(os.tcgetpgrp(0)==os.getpgrp())']);deadline=time.monotonic()+6;events=[]
            while time.monotonic()<deadline:
                events+=session.drain()
                if any(e['type']=='exit' for e in events):break
                time.sleep(.02)
            text=''.join(e.get('text','') for e in events);self.assertGreaterEqual(text.count('True'),2)
        finally:session.close()
    def test_stop_loop(self):
        session=ProcessSession();session.start([sys.executable,'-c','while True: pass'],tty=False);process=session.process;session.close();self.assertIsNotNone(process.poll())


class GitTests(unittest.TestCase):
    def setUp(self):
        import shutil
        if not shutil.which('git'):self.skipTest('git unavailable')
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.command('init');self.command('config','user.name','ExpertIDLE Test');self.command('config','user.email','test@example.invalid')
    def tearDown(self):
        if hasattr(self,'temp'):self.temp.cleanup()
    def command(self,*args):return GitService.command(self.root,*args)
    def execute(self,action,**kwargs):return GitService.execute({'action':action,'cwd':str(self.root),**kwargs})
    def test_porcelain_special_name(self):
        raw=b'?? strange\nname.py\0R  new.py\0old.py\0';items=parse_status(raw);self.assertEqual(items[0]['path'],'strange\nname.py');self.assertEqual(items[1]['original'],'old.py')
    def test_untracked_diff(self):
        (self.root/'файл.py').write_text('x=42\n');self.assertIn('+x=42',self.execute('diff',path='файл.py',untracked=True)['text'])
    def test_stage_commit_modify_diff_unstage(self):
        (self.root/'a.py').write_text('x=1\n');self.execute('stage',path='a.py');self.assertTrue(self.execute('status')['items'][0]['staged']);self.execute('commit',message='initial')
        (self.root/'a.py').write_text('x=2\n');self.assertIn('+x=2',self.execute('diff',path='a.py')['text']);self.execute('stage',path='a.py');self.execute('unstage',path='a.py');self.assertFalse(self.execute('status')['items'][0]['staged'])
    def test_unstage_before_first_commit(self):
        (self.root/'a.py').write_text('x=1');self.execute('stage',path='a.py');self.execute('unstage',path='a.py');self.assertEqual(self.execute('status')['items'][0]['status'],'??')
    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):self.execute('diff',path='../outside')
    def test_empty_commit_message_rejected(self):
        with self.assertRaises(ValueError):self.execute('commit',message='  ')

if __name__=='__main__':unittest.main()
