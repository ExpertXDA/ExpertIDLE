"""Stage 0 executable/core tests. Native Windows execution is a separate gate."""
from __future__ import annotations
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from expertidle.install_transaction import LauncherTransaction, STABLE_FILES, JOURNAL_NAME
from expertidle.distribution import ensure_install_root
from expertidle.setup_protocol import redact,write_native_status,check_cancel,InstallCancelled
from tools.inspect_installer import resources
ROOT=Path(__file__).resolve().parents[1]


class LauncherTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name);self.root=ensure_install_root(self.folder/'app')
        self.old={name:('old '+name).encode() for name in STABLE_FILES}
        for n,data in self.old.items():(self.root/n).write_bytes(data)
        self.old_state={'version':'0.3.0-qt.14','release':'versions/old','runtime':'runtimes/old','product':'ExpertIDLE','schema':1}
        self.state_bytes=json.dumps(self.old_state).encode();(self.root/'current.json').write_bytes(self.state_bytes)
        self.target={'version':'0.4.0-preview.1','release':'versions/new','runtime':'runtimes/new'}
        self.new={n:('new '+n).encode() for n in STABLE_FILES};self.tx=LauncherTransaction(self.root)
        self.profile=self.folder/'profile';self.profile.mkdir()
        for name in ('settings.json','recovery.json','shell-draft.json','history.json'):(self.profile/name).write_bytes(('пользователь '+name).encode())
        self.profile_before={p.name:p.read_bytes() for p in self.profile.iterdir()}
    def tearDown(self):self.temp.cleanup()
    def old_restored(self):
        self.assertEqual({n:(self.root/n).read_bytes() for n in STABLE_FILES},self.old)
        self.assertEqual((self.root/'current.json').read_bytes(),self.state_bytes)
        self.assertEqual({p.name:p.read_bytes() for p in self.profile.iterdir()},self.profile_before)
    def test_preparation_is_readonly_for_active_files(self):
        self.tx.prepare(self.new,self.target);self.old_restored()
    def test_full_rollback_includes_exe_icon_helpers_and_ini(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);self.tx.rollback();self.old_restored()
    def test_each_stable_write_failure_is_recoverable(self):
        import expertidle.install_transaction as module
        actual=module.atomic_write
        for failing in STABLE_FILES:
            with self.subTest(file=failing):
                self.tx.prepare(self.new,self.target)
                def write(path,data):
                    if Path(path)==self.root/failing:raise OSError('injected disk error')
                    return actual(path,data)
                with patch.object(module,'atomic_write',side_effect=write):
                    with self.assertRaises(OSError):self.tx.apply(self.new)
                self.tx.rollback();self.old_restored()
    def test_crash_before_pointer_restores_next_run(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new)
        self.assertEqual(LauncherTransaction(self.root).recover(),'rolled_back_interrupted_update');self.old_restored()
    def test_crash_after_pointer_finalizes_next_run(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);(self.root/'current.json').write_text(json.dumps(self.target))
        self.assertEqual(LauncherTransaction(self.root).recover(),'completed_committed_update')
        self.assertEqual({n:(self.root/n).read_bytes() for n in STABLE_FILES},self.new)
        self.assertFalse(self.tx.directory.exists())
    def test_no_commit_when_one_stable_file_wrong(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);(self.root/'current.json').write_text(json.dumps(self.target));(self.root/'ExpertIDLE.exe').write_bytes(b'broken')
        self.assertEqual(LauncherTransaction(self.root).recover(),'rolled_back_interrupted_update');self.old_restored()
    def test_recover_without_journal_is_noop(self):self.assertEqual(self.tx.recover(),'none')
    def test_partial_backup_discarded_without_touching_active(self):
        self.tx.directory.mkdir();(self.tx.directory/'ExpertIDLE.exe.old').write_bytes(b'partial')
        self.assertEqual(self.tx.recover(),'discarded_incomplete_backup');self.old_restored()
    def test_unknown_partial_backup_refused(self):
        self.tx.directory.mkdir();(self.tx.directory/'foreign.txt').write_text('keep')
        with self.assertRaises(ValueError):self.tx.recover()
        self.assertTrue((self.tx.directory/'foreign.txt').exists())
    def test_tampered_backup_not_restored(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);(self.tx.directory/'ExpertIDLE.exe.old').write_bytes(b'bad')
        with self.assertRaises(ValueError):self.tx.rollback()
        self.assertEqual((self.root/'ExpertIDLE.exe').read_bytes(),self.new['ExpertIDLE.exe'])
    def test_tampered_journal_path_refused(self):
        self.tx.prepare(self.new,self.target);info=json.loads((self.tx.directory/'journal.json').read_bytes());info['old']['../outside']={'exists':False};(self.tx.directory/'journal.json').write_text(json.dumps(info))
        with self.assertRaises(ValueError):LauncherTransaction(self.root).recover()
    def test_new_files_cannot_change_after_preparation(self):
        self.tx.prepare(self.new,self.target);self.new['ExpertIDLE.exe']=b'changed'
        with self.assertRaises(ValueError):self.tx.apply(self.new)
        self.tx.rollback();self.old_restored()
    def test_foreign_root_refused(self):
        path=self.folder/'foreign';path.mkdir()
        with self.assertRaises(FileNotFoundError):LauncherTransaction(path)
    def test_symbolic_launcher_refused(self):
        (self.root/'ExpertIDLE.exe').unlink();(self.root/'ExpertIDLE.exe').symlink_to(self.profile/'settings.json')
        with self.assertRaises(ValueError):self.tx.prepare(self.new,self.target)
    def test_first_install_failure_restores_absence(self):
        for n in (*STABLE_FILES,'current.json'):(self.root/n).unlink()
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);self.tx.rollback()
        for n in (*STABLE_FILES,'current.json'):self.assertFalse((self.root/n).exists())
    def test_repeated_recovery_idempotent(self):
        self.tx.prepare(self.new,self.target);self.tx.apply(self.new);self.tx.recover();self.assertEqual(self.tx.recover(),'none');self.old_restored()
    def test_uncommitted_finish_refused(self):
        self.tx.prepare(self.new,self.target)
        with self.assertRaises(RuntimeError):self.tx.finish()


class ProtocolTests(unittest.TestCase):
    def test_native_status_unicode_and_clamping(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'state.ini';write_native_status(p,status='working',message='Проверка\nPython',phase='prepare',percent=999)
            text=p.read_text(encoding='utf-16');self.assertIn('Проверка Python',text);self.assertIn('percent=100',text)
    def test_status_injection_removed(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'state.ini';write_native_status(p,status='working',message='x\r\n[Worker]\nstatus=done',phase='x')
            self.assertEqual(p.read_text(encoding='utf-16').count('\nstatus='),1)
    def test_invalid_status_rejected(self):
        with self.assertRaises(ValueError):write_native_status(Path('unused'),status='oops',message='',phase='')
    def test_cancel_explicit_token_only(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'cancel';check_cancel(p);p.write_text('cancel')
            with self.assertRaises(InstallCancelled):check_cancel(p)
    def test_credentials_and_account_names_redacted(self):
        raw=r'C:\Users\person\AppData\Temp https://bob:secret@example.com/a?token=abc password=hidden api_key=secret'
        text=redact(raw,profile=r'C:\Users\person')
        for value in ('person','bob','secret','hidden','abc'):self.assertNotIn(value,text)
        self.assertIn('%USERPROFILE%',text)
    def test_python_probe_really_executes(self):
        p=subprocess.run([sys.executable,'-I','-S',ROOT/'windows/setup_python_probe.py'],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0);data=json.loads(p.stdout);self.assertTrue(data['ok']);self.assertEqual(data['executable'],sys.executable)
    def test_cancel_stops_own_real_child(self):
        import windows.install_worker as worker
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);token=folder/'cancel';worker.CANCEL_PATH=token
            timer=threading.Timer(.25,lambda:token.write_text('cancel'));timer.start()
            try:
                with self.assertRaises(InstallCancelled):worker.execute([sys.executable,'-u','-c','import time;print("ready");time.sleep(60)'],folder/'log',timeout=10)
                self.assertIn('ready',(folder/'log').read_text())
            finally:timer.join();worker.CANCEL_PATH=None
    def test_actual_command_failure_recorded(self):
        import windows.install_worker as worker
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'log'
            with self.assertRaises(RuntimeError):worker.execute([sys.executable,'-c','raise SystemExit(7)'],p,timeout=5)
            self.assertIn('code=7',p.read_text())
    def test_command_timeout_is_bounded(self):
        import windows.install_worker as worker
        with tempfile.TemporaryDirectory() as td:
            start=time.monotonic()
            with self.assertRaises(TimeoutError):worker.execute([sys.executable,'-c','import time;time.sleep(20)'],Path(td)/'log',timeout=.2)
            self.assertLess(time.monotonic()-start,5)


class PrecompiledHostTests(unittest.TestCase):
    def test_prebuilt_host_is_actual_x64_gui_pe(self):
        data=resources(ROOT/'windows/ExpertIDLE.SetupHost.exe');self.assertIn((24,1,0x409),data);self.assertEqual(sum(k[0]==3 for k in data),9)
    def test_correct_author_and_product_in_host(self):
        data=resources(ROOT/'windows/ExpertIDLE.SetupHost.exe')[(16,1,0x409)]
        self.assertIn('ExpertX_DA'.encode('utf-16le'),data);self.assertIn('ExpertIDLE'.encode('utf-16le'),data)
    def test_bootstrap_executes_binary_not_compiler(self):
        s=(ROOT/'windows/setup_single.c').read_text()
        self.assertNotIn('csc.exe',s);self.assertNotIn('setup_host.cs',s);self.assertIn('extract_verified(202,host',s);self.assertIn('CreateProcessW(host',s)
    def test_no_dynamic_types_in_active_powershell(self):
        for name in ('setup.ps1','setup_extract.ps1.in','setup_discover.ps1','local_bootstrap.ps1','discovery.ps1'):
            with self.subTest(name=name):
                text=(ROOT/'windows'/name).read_text(encoding='utf-8-sig')
                self.assertIsNone(re.search(r'^\s*Add-Type\b',text,re.M|re.I));self.assertIsNone(re.search(r'(?i)(?:csc|mcs|vbc)\.exe',text))
    def test_all_dependency_refs_in_legacy_build_audit(self):
        text=(ROOT/'tools/audit_legacy_wpf.ps1').read_text();self.assertIn('System.Xaml.dll',text);self.assertIn('/warnaserror+',text)
    def test_corrected_callback_preserved(self):
        s=(ROOT/'docs/legacy-wpf/setup_visual.cs').read_text(encoding='utf-8-sig')
        self.assertIn('OnLevelValueChanged',s);self.assertNotRegex(s,r'\bvoid\s+Changed\(')
    def test_cancellation_does_not_kill_editor(self):
        s=(ROOT/'windows/native/setup_host.c').read_text()
        self.assertIn('write_bytes(cancel_file',s);self.assertIn('if(phase==3)',s);self.assertNotIn('taskkill',s)
    def test_dependency_free_native_ui_source(self):
        s=(ROOT/'windows/native/setup_host.c').read_text()
        self.assertIn('CreateWindowExW',s);self.assertNotIn('PresentationFramework',s);self.assertNotIn('mscoree',s)
    def test_status_and_worker_actions_have_bounds(self):
        s=(ROOT/'windows/native/setup_host.c').read_text()
        for token in ('150000','32768','262144','GetExitCodeProcess'):
            self.assertIn(token,s+(ROOT/'windows/native/common.h').read_text())
    def test_no_external_notepad(self):
        for name in ('windows/setup.ps1','windows/native/setup_host.c'):
            self.assertNotIn('notepad.exe',(ROOT/name).read_text(encoding='utf-8-sig').lower())
    def test_unchanged_approved_icon(self):
        self.assertEqual(hashlib.sha256((ROOT/'assets/approved-icon.png').read_bytes()).hexdigest(),'13f06f511071dda61ef929009dd74f88034437b0b09c40ea47c69e1d425a92d8')
    def test_own_process_probe_precedes_all_launcher_writes(self):
        s=(ROOT/'windows/install_worker.py').read_text();main=s[s.index('def main():'):]
        self.assertLess(main.index('probe_native_host('),main.index('transaction.apply('))
    def test_approved_package_digest_reaches_extraction(self):
        maintenance=(ROOT/'expertidle/qtui/maintenance.py').read_text();ui=(ROOT/'windows/update_ui.py').read_text()
        dialog=(ROOT/'expertidle/qtui/update_dialog.py').read_text();worker=(ROOT/'windows/install_worker.py').read_text()
        self.assertLess(maintenance.index('stage_archive(Path(path))'),maintenance.index('QMessageBox.question'))
        self.assertIn('inspect_archive(package,expected_sha256=package_sha256)',maintenance)
        self.assertIn("'--package-sha256',package_sha256",maintenance)
        self.assertIn("add_argument('--package-sha256',required=True)",ui)
        self.assertIn('package_sha256=args.package_sha256',ui)
        self.assertIn("command.extend(['--package-sha256',self.package_sha256])",dialog)
        self.assertIn('if args.package_sha256 is not None or source.is_file():',worker)
        self.assertIn('expected_sha256=args.package_sha256',worker)
    def test_commit_failure_rolls_back_bundle(self):
        s=(ROOT/'windows/install_worker.py').read_text();self.assertIn('transaction.rollback()',s);self.assertIn('transaction.recover()',s)


class NativeABIAndQuotingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name!='nt' and not shutil.which('clang'):raise unittest.SkipTest('clang unavailable')
        cls.tmp=tempfile.TemporaryDirectory();folder=Path(cls.tmp.name)
        source=folder/'probe.c'
        source.write_text('#include "'+str(ROOT/'windows/native/common.h')+'"\n'
                          'int test_quote(PW out, unsigned cap, CW input){return quote(out,cap,input);}\n'
                          'unsigned size_start(void){return sizeof(STARTUPINFOW);}\n'
                          'unsigned size_class(void){return sizeof(WNDCLASSEXW);}\n'
                          'unsigned size_ofn(void){return sizeof(OPENFILENAMEW);}\n')
        cls.dll=folder/('abi.dll' if os.name=='nt' else 'abi.so')
        from tools.native_test_build import build_shared
        build_shared(source,cls.dll,['test_quote','size_start','size_class','size_ofn'])
        cls.lib=ctypes.CDLL(str(cls.dll));cls.lib.test_quote.argtypes=[ctypes.POINTER(ctypes.c_uint16),ctypes.c_uint,ctypes.POINTER(ctypes.c_uint16)]
    @classmethod
    def tearDownClass(cls):
        from tools.native_test_build import unload_shared
        unload_shared(cls.lib);cls.tmp.cleanup()
    def quoted(self,text,cap=4096):
        src=(ctypes.c_uint16*((len(text.encode('utf-16le'))//2)+1)).from_buffer_copy(text.encode('utf-16le')+b'\0\0')
        out=(ctypes.c_uint16*cap)();ok=self.lib.test_quote(out,cap,src)
        value=bytes(out).decode('utf-16le').split('\0')[0];return ok,value
    def test_windows_x64_struct_layout(self):
        self.assertEqual(self.lib.size_start(),104);self.assertEqual(self.lib.size_class(),80);self.assertEqual(self.lib.size_ofn(),152)
    def test_space_and_unicode_path(self):self.assertEqual(self.quoted('C:\\Мой путь\\python.exe'),(1,'"C:\\Мой путь\\python.exe" '))
    def test_trailing_backslash_is_doubled(self):self.assertEqual(self.quoted('C:\\space dir\\'),(1,'"C:\\space dir\\\\" '))
    def test_embedded_quotes_escaped(self):self.assertEqual(self.quoted('hello"there'),(1,'"hello\\"there" '))
    def test_no_truncation_success(self):self.assertEqual(self.quoted('long'*30,10)[0],0)


class WorkerTransactionIntegrationTests(unittest.TestCase):
    """Actual main(), staging/activation/launcher writes. OS registration and venv are explicit fakes."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name)
        self.root=self.base/'app';self.profile=self.base/'profile';self.profile.mkdir()
        self.data={'settings-0.3.json':b'{"theme":"Classic Light"}', 'recovery.json':b'unsaved','console-session.json':b'history+draft'}
        for name,data in self.data.items():(self.profile/name).write_bytes(data)
        self.patches=[]
        import windows.install_worker as worker
        self.worker=worker
        self.patches.append(patch.dict(os.environ,{'EXPERTIDLE_CONFIG_DIR':str(self.profile)}))
        self.patches.append(patch.object(worker,'prepare_runtime',side_effect=self.runtime))
        self.patches.append(patch.object(worker,'probe_native_host'))
        self.registration=patch.object(worker,'register_windows');self.patches.append(self.registration)
        self.unreg=patch.object(worker,'unregister_failed_install');self.patches.append(self.unreg)
        for item in self.patches:item.start()
    def tearDown(self):
        for item in reversed(self.patches):item.stop()
        self.worker.CANCEL_PATH=None;self.worker.COMMITTING=False;self.tmp.cleanup()
    def runtime(self,root,release,log,progress):
        path=root/'runtimes'/'fixture';path.mkdir(parents=True,exist_ok=True);return path,Path(sys.executable)
    def source(self,version):
        from tests.test_distribution import package
        p=self.base/('source-'+version)
        mapping={'windows/ExpertIDLE.exe':b'MZ-fixture-'+version.encode(),'windows/runtime_host.py':b'helper',
                 'windows/uninstall_cleanup.py':b'cleanup','assets/ExpertIDLE.ico':b'icon'}
        package(p,version,extra=mapping);return p
    def run_install(self,source):
        args=['install_worker','--package',str(source),'--destination',str(self.root),'--status',str(self.base/'status.json'),'--native-status',str(self.base/'status.ini')]
        with patch.object(sys,'argv',args):return self.worker.main()
    def snapshot(self):return {n:(self.root/n).read_bytes() for n in (*STABLE_FILES,'current.json')}
    def check_profile(self):
        for n,b in self.data.items():self.assertEqual((self.profile/n).read_bytes(),b)
    def test_fresh_install_then_actual_backend_update(self):
        from expertidle.distribution import load_state
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0)
        self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),0)
        self.assertEqual(load_state(self.root)['previous']['version'],'0.3.0-qt.14');self.check_profile()
    def test_same_package_is_idempotent(self):
        source=self.source('0.4.0-preview.1');self.assertEqual(self.run_install(source),0);before=self.snapshot()
        self.assertEqual(self.run_install(source),0);self.assertEqual(before,self.snapshot());self.check_profile()
    def test_dependency_failure_preserves_old_launcher(self):
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0);before=self.snapshot()
        with patch.object(self.worker,'prepare_runtime',side_effect=RuntimeError('dependency failure')):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1)
        self.assertEqual(before,self.snapshot());self.check_profile()
    def test_register_failure_after_files_rolled_back(self):
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0);before=self.snapshot()
        with patch.object(self.worker,'register_windows',side_effect=[RuntimeError('registry failure'),None]):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1)
        self.assertEqual(before,self.snapshot());self.check_profile()
    def test_activation_failure_after_register_restores_every_byte(self):
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0);before=self.snapshot()
        with patch.object(self.worker,'activate',side_effect=OSError('disk full')):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1)
        self.assertEqual(before,self.snapshot());self.check_profile()
    def test_no_first_install_launcher_on_activation_failure(self):
        with patch.object(self.worker,'activate',side_effect=OSError('disk full')):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1)
        self.assertFalse((self.root/'current.json').exists());self.assertFalse((self.root/'ExpertIDLE.exe').exists());self.check_profile()
    def test_cancel_before_commit_preserves_previous_version(self):
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0);before=self.snapshot()
        with patch.object(self.worker,'probe_native_host',side_effect=InstallCancelled('cancel')):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1223)
        self.assertEqual(before,self.snapshot());self.check_profile()
    def test_native_host_failure_blocks_activation(self):
        self.assertEqual(self.run_install(self.source('0.3.0-qt.14')),0);before=self.snapshot()
        with patch.object(self.worker,'probe_native_host',side_effect=RuntimeError('wrong process image')):
            self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1)
        self.assertEqual(before,self.snapshot());self.check_profile()
    def test_newer_installed_version_not_downgraded(self):
        self.assertEqual(self.run_install(self.source('0.4.1')),0);before=self.snapshot()
        self.assertEqual(self.run_install(self.source('0.4.0-preview.1')),1);self.assertEqual(before,self.snapshot());self.check_profile()
    def test_native_gate_not_run_on_linux(self):
        if os.name=='nt':self.skipTest('negative Linux gate')
        p=subprocess.run([sys.executable,str(ROOT/'tools/windows_stage0_acceptance.py'),'--installer',str(ROOT/'ExpertIDLE-Setup.exe'),'--output',str(self.base/'evidence')],capture_output=True,timeout=15)
        self.assertEqual(p.returncode,2);report=json.loads((self.base/'evidence/stage0-windows-report.json').read_text());self.assertEqual(report['status'],'BLOCKED');self.assertFalse(report['installation_performed'])



class InterruptedFirstInstallDiscoveryTests(unittest.TestCase):
    def test_marked_incomplete_root_is_repairable_readonly(self):
        from expertidle.installation import discover_installations
        with tempfile.TemporaryDirectory() as td:
            root=ensure_install_root(Path(td)/'app');before={p.name:p.read_bytes() for p in root.iterdir()}
            found,invalid=discover_installations([('default',root)])
            self.assertFalse(invalid);self.assertEqual(len(found),1);self.assertTrue(found[0].incomplete)
            self.assertEqual({p.name:p.read_bytes() for p in root.iterdir()},before)
    def test_corrupt_state_is_not_reclassified_as_incomplete(self):
        from expertidle.installation import discover_installations
        with tempfile.TemporaryDirectory() as td:
            root=ensure_install_root(Path(td)/'app');(root/'current.json').write_text('bad json')
            found,bad=discover_installations([('default',root)])
            self.assertFalse(found);self.assertEqual(len(bad),1)
    def test_foreign_folder_without_marker_not_incomplete(self):
        from expertidle.installation import discover_installations
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'project.py').write_text('mine')
            found,bad=discover_installations([('default',root)])
            self.assertFalse(found);self.assertEqual(len(bad),1);self.assertEqual((root/'project.py').read_text(),'mine')
    def test_powershell_discovery_matches_core_policy(self):
        s=(ROOT/'windows/discovery.ps1').read_text(encoding='utf-8-sig')
        self.assertIn("Partial=$true",s);self.assertIn("Version='0.0.0'",s)
        d=(ROOT/'windows/setup_discover.ps1').read_text(encoding='utf-8-sig')
        self.assertIn("if($entry.Partial){'repair'}",d)



class BootstrapDiagnosticContracts(unittest.TestCase):
    def test_native_early_failure_has_independent_log(self):
        s=(ROOT/'windows/native/setup_host.c').read_text()
        self.assertIn('static void failure(CW message){bootstrap_note(message);',s)
        self.assertIn('Native precompiled GUI started',s)
    def test_hidden_worker_failures_reach_gui_log(self):
        for name in ('setup_extract.ps1.in','setup_discover.ps1'):
            with self.subTest(name=name):
                self.assertIn('[Console]::Error.WriteLine',(ROOT/'windows'/name).read_text(encoding='utf-8-sig'))
    def test_compact_accepts_only_explicit_selftest(self):
        s=(ROOT/'windows/setup_single.c').read_text();self.assertIn('argc!=3',s);self.assertIn('weq(argv[1],L"--self-test")',s)
        self.assertIn('wcat(cmd,CAP,L"--bootstrap ")',s)
        self.assertIn('wcat(cmd,CAP,L"--self-test ")',s)
        self.assertIn('CreateProcessW(host,cmd,0,0,0,0,0,0,&si,&pi)',s)
        self.assertIn('attempt<51',s);self.assertIn('Sleep(100)',s)
    def test_selftest_measures_owner_and_image(self):
        s=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('GetWindowThreadProcessId(main_window,&owner)',s);self.assertIn('GetModuleFileNameW(0,buffer,CAP)',s)

if __name__=='__main__':unittest.main()
