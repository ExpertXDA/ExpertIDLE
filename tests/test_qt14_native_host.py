"""Native-host contracts + actual Linux embedding proof. Windows is NOT_RUN.

The Linux C harness calls public Py_Main with the same -I/-S argv contract. It
proves in-process Qt/venv setup, not WinAPI/DLL-loader/WPF/Task Manager behavior.
"""
from __future__ import annotations
import configparser,hashlib,importlib.util,json,os,shutil,subprocess,sys,sysconfig,tempfile,unittest
from pathlib import Path
from windows.runtime_host import launcher_config
from windows.uninstall_cleanup import validate_root
from tools.inspect_installer import resources
ROOT=Path(__file__).resolve().parents[1]

class InstallerSourceTests(unittest.TestCase):
    def test_wpf_changed_callback_renamed(self):
        s=(ROOT/'windows/setup_visual.cs').read_text(encoding='utf-8-sig')
        self.assertIn('new PropertyMetadata(1.0,OnLevelValueChanged)',s)
        self.assertIn('static void OnLevelValueChanged(',s)
        self.assertNotIn('static void Changed(',s)
        self.assertNotIn('#pragma warning disable',s)
    def test_no_ignore_warnings_workaround(self):
        s=(ROOT/'windows/setup.ps1').read_text(encoding='utf-8-sig')
        self.assertNotIn('-IgnoreWarnings',s)
    def test_embedded_api_not_python_child(self):
        s=(ROOT/'windows/launcher.c').read_text()
        self.assertIn('GetProcAddress(module,"Py_Main")',s)
        self.assertIn('py_main(count+5,args)',s)
        # A single hidden helper is permitted only for legacy metadata migration.
        self.assertEqual(s.count('if(!CreateProcessW('),1)
        self.assertIn('--prepare-native-host',s)
        self.assertIn('migrate_legacy_launcher();',s)
        self.assertNotIn('Py_SetPythonHome',s)
    def test_dll_absolute_and_restricted_search(self):
        s=(ROOT/'windows/launcher.c').read_text()
        self.assertIn('!absolute(out)',s);self.assertIn('0x00000100|0x00001000',s)
    def test_native_args_isolated(self):
        s=(ROOT/'windows/launcher.c').read_text()
        self.assertIn('args[1]=L"-I"',s);self.assertIn('args[2]=L"-S"',s)
        self.assertIn('CommandLineToArgvW',s)
    def test_probe_before_launcher_mutation(self):
        s=(ROOT/'windows/install_worker.py').read_text()
        self.assertLess(s.index('probe_native_host(root,release,runtime,base,native_dll,log)'),s.index("transaction.apply("))
    def test_probe_tests_real_image(self):
        s=(ROOT/'windows/host_probe.py').read_text()
        self.assertIn("Path(buf.value).name.lower()=='expertidle.exe'",s)
        self.assertIn('QApplication([])',s)
    def test_rollback_rewrites_host_and_reexecutes(self):
        s=(ROOT/'windows/launch.pyw').read_text()
        self.assertIn('runtime_host.write_launcher_config(ROOT,base,dll)',s)
        self.assertIn("subprocess.Popen([str(ROOT/'ExpertIDLE.exe')",s)
    def test_launcher_helper_independent_of_old_release(self):
        s=(ROOT/'windows/runtime_host.py').read_text()
        self.assertNotIn('from expertidle',s);self.assertNotIn('from .storage',s)
    def test_uninstall_waits_without_killing(self):
        s=(ROOT/'windows/uninstall_cleanup.py').read_text()
        self.assertIn('WaitForSingleObject',s);self.assertNotIn('TerminateProcess',s)
        self.assertLess(s.index('wait_for_host(int(sys.argv[2]))'),s.index('shutil.rmtree(root)'))
    def test_ini_utf16_unicode(self):
        data=launcher_config(Path('C:/Мои программы/Python/python.exe'),Path('C:/Мои программы/Python/python315.dll'))
        parser=configparser.ConfigParser(interpolation=None);parser.read_string(data.decode('utf-16'))
        self.assertIn('Мои программы',parser['ExpertIDLE']['Python']);self.assertIn('315.dll',parser['ExpertIDLE']['PythonDLL'])
    def test_ini_rejects_injected_newline(self):
        with self.assertRaises(ValueError):launcher_config(Path('C:/p\nBad=1/python.exe'),Path('C:/python315.dll'))
    def test_ini_rejects_quote(self):
        with self.assertRaises(ValueError):launcher_config(Path('C:/p"/python.exe'),Path('C:/python315.dll'))

    def test_legacy_copy_migrates_without_touching_profile(self):
        import runpy
        from unittest.mock import patch
        from windows import runtime_host
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);release=root/'versions/0.3.0-qt.14';(release/'windows').mkdir(parents=True)
            for name in ('runtime_host.py','uninstall_cleanup.py'):
                shutil.copyfile(ROOT/'windows'/name,release/'windows'/name)
            shutil.copyfile(ROOT/'windows/launch.pyw',root/'launch.pyw')
            state={'release':'versions/0.3.0-qt.14','base_python':'C:/Python315/python.exe','runtime':'runtimes/private'}
            raw=json.dumps(state).encode();(root/'current.json').write_bytes(raw)
            (root/'launcher.ini').write_bytes('[ExpertIDLE]\nPython=C:/Python315/pythonw.exe\n'.encode('utf-16'))
            (root/'user-project.py').write_bytes(b'print(42)\r\n')
            code=runpy.run_path(str(root/'launch.pyw'),run_name='migration_test')
            globals_=code['main'].__globals__
            with patch.dict(globals_,load_runtime_host=lambda:runtime_host),patch.object(runtime_host,'python_dll_path',return_value=Path('C:/Python315/python315.dll')),patch.object(sys,'argv',['launch.pyw','--prepare-native-host']):
                self.assertEqual(code['main'](),0)
            self.assertIn('PythonDLL=',(root/'launcher.ini').read_text(encoding='utf-16'))
            self.assertEqual((root/'runtime_host.py').read_bytes(),(ROOT/'windows/runtime_host.py').read_bytes())
            self.assertEqual((root/'uninstall_cleanup.py').read_bytes(),(ROOT/'windows/uninstall_cleanup.py').read_bytes())
            self.assertEqual((root/'current.json').read_bytes(),raw);self.assertEqual((root/'user-project.py').read_bytes(),b'print(42)\r\n')
    def test_legacy_helper_cannot_load_outside_versions(self):
        import runpy
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);shutil.copyfile(ROOT/'windows/launch.pyw',root/'launch.pyw')
            (root/'current.json').write_text(json.dumps({'release':'../outside'}))
            code=runpy.run_path(str(root/'launch.pyw'),run_name='migration_test')
            # Explicitly force the missing stable helper route.
            old=sys.modules.pop('runtime_host',None)
            try:
                with self.assertRaises(RuntimeError):code['load_runtime_host']()
            finally:
                if old is not None:sys.modules['runtime_host']=old

    def test_pe_version_identifies_application(self):
        data=resources(ROOT/'windows/ExpertIDLE.exe')[(16,1,0x409)]
        for text in ('ExpertIDLE','ExpertIDLE.exe','ExpertX_DA','FileDescription'):
            self.assertIn(text.encode('utf-16le'),data)
    def test_launcher_still_gui_and_nine_icons(self):
        data=resources(ROOT/'windows/ExpertIDLE.exe')
        self.assertEqual(sum(k[0]==3 for k in data),9)
        self.assertIn(b'PerMonitorV2',data[(24,1,0x409)])
        self.assertIn(b'<supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"',data[(24,1,0x409)])
    def test_cleanup_rejects_wrong_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'installed';p.mkdir();f=p/'.expertidle-install.json';f.write_text('{"product":"Other"}')
            with self.assertRaises(ValueError):validate_root(p,hashlib.sha256(f.read_bytes()).hexdigest())
    def test_cleanup_rejects_changed_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'installed';p.mkdir();f=p/'.expertidle-install.json';f.write_text('{"product":"ExpertIDLE"}')
            with self.assertRaises(ValueError):validate_root(p,'0'*64)
    def test_cleanup_valid_marker_no_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'installed';p.mkdir();f=p/'.expertidle-install.json';f.write_text('{"product":"ExpertIDLE"}')
            checksum=hashlib.sha256(f.read_bytes()).hexdigest();self.assertEqual(validate_root(p,checksum),p)
            self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(),checksum)

@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('clang'),'Linux embedding harness needs clang')
class LinuxEmbeddingTests(unittest.TestCase):
    def test_actual_native_pid_hosts_python_and_qt(self):
        with tempfile.TemporaryDirectory(prefix='ExpertIDLE-Embed-') as tmp:
            tmp=Path(tmp);root=tmp/'installed';release=root/'versions/test';release.mkdir(parents=True)
            runtime=root/'runtimes/test';packages=runtime/f'lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages';packages.mkdir(parents=True)
            (runtime/'bin').mkdir();(runtime/'bin/python').symlink_to(sys.executable)
            for package in ('PySide6','shiboken6'):
                source=Path(importlib.util.find_spec(package).origin).parent
                (packages/package).symlink_to(source,target_is_directory=True)
            (packages/'fixture.py').write_text('value=42\n')
            shutil.copyfile(ROOT/'windows/runtime_host.py',tmp/'runtime_host.py')
            state={'runtime':'runtimes/test','release':'versions/test','base_python':sys._base_executable}
            output=tmp/'result.json'
            script=tmp/'boot.py';script.write_text('''import sys,os,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import runtime_host
root=Path(sys.argv[1]);state=json.loads(sys.argv[2]);out=Path(sys.argv[3])
release,binary=runtime_host.configure_runtime(root,state,windows=False)
import fixture
from PySide6.QtWidgets import QApplication,QWidget
app=QApplication([]);w=QWidget();w.show();app.processEvents()
out.write_text(json.dumps(dict(pid=os.getpid(),image=str(Path('/proc/self/exe').resolve()),
    prefix=sys.prefix,python=sys.executable,fixture=fixture.value,qt=not w.grab().isNull(),
    isolated=sys.flags.isolated,nosite=sys.flags.no_site)))
w.close()
''')
            c=tmp/'host.c';c.write_text(r'''#include <dlfcn.h>
#include <stdlib.h>
#include <wchar.h>
#include <locale.h>
int main(int argc,char **argv){
 setlocale(LC_ALL,"");
 void *dll=dlopen(argv[1],RTLD_NOW|RTLD_GLOBAL); if(!dll)return 21;
 int (*py_main)(int,wchar_t**)=dlsym(dll,"Py_Main");if(!py_main)return 22;
 wchar_t **args=calloc(argc-1,sizeof(wchar_t*));
 for(int i=2;i<argc;i++){size_t n=mbstowcs(NULL,argv[i],0);if(n==(size_t)-1)return 23;args[i-2]=calloc(n+1,sizeof(wchar_t));mbstowcs(args[i-2],argv[i],n+1);}
 return py_main(argc-2,args);
}''')
            exe=tmp/'ExpertIDLE';subprocess.run(['clang',str(c),'-ldl','-o',str(exe)],check=True,capture_output=True)
            library=Path(sysconfig.get_config_var('LIBDIR'))/sysconfig.get_config_var('LDLIBRARY')
            env=os.environ.copy();env['QT_QPA_PLATFORM']='offscreen';env['PYTHONPATH']='/does/not/belong';env['PYTHONHOME']='/does/not/belong'
            command=[str(exe),str(library),sys._base_executable,'-I','-S','-X','utf8',str(script),str(root),json.dumps(state),str(output)]
            with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env) as process:
                stdout,stderr=process.communicate(timeout=30);self.assertEqual(process.returncode,0,stderr.decode())
                result=json.loads(output.read_text());self.assertEqual(result['pid'],process.pid)
            self.assertEqual(result['image'],str(exe));self.assertEqual(result['python'],str(runtime/'bin/python'))
            self.assertEqual(result['prefix'],str(runtime));self.assertEqual(result['fixture'],42);self.assertTrue(result['qt'])
            self.assertTrue(result['isolated']);self.assertTrue(result['nosite'])
            destination=ROOT/'verification/qt14';destination.mkdir(parents=True,exist_ok=True)
            (destination/'linux-native-host-proof.json').write_text(json.dumps({**result,'status':'PASS','windows':'NOT_RUN'},indent=2))

if __name__=='__main__':unittest.main()
