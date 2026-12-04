"""Installer backend. Only the current user's app directory is modified."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile
import traceback
import time
import threading
import platform

SOURCE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SOURCE))
from expertidle.distribution import stage_release,extract_archive,activate,ensure_install_root,load_state
from expertidle.runtime import requirements_name,supports_version
from expertidle.storage import atomic_write,config_directory
from expertidle.recovery import InstanceLock
from expertidle.installation import update_mode,write_location
from windows.runtime_host import python_dll_path,write_launcher_config,launcher_config
from expertidle.install_transaction import LauncherTransaction, STABLE_FILES
from expertidle.setup_protocol import InstallCancelled,check_cancel,write_native_status,log_event,redact
from expertidle import __version__

CANCEL_PATH=None
COMMITTING=False


def hidden():return {'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}


def execute(args,log,timeout=1800,env=None):
    """Stream redacted output; cancellation never terminates the user's editor."""
    check_cancel(None if COMMITTING else CANCEL_PATH)
    log_event(log,'process.start',repr([str(x) for x in args]))
    process=subprocess.Popen([str(x) for x in args],stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,env=env,**hidden())
    errors=[]
    def drain():
        try:
            assert process.stdout is not None
            # Bounded chunks even for tools emitting a single giant line.
            while True:
                line=process.stdout.readline(65536)
                if not line:break
                log_event(log,'process.output',line.decode('utf-8',errors='replace').rstrip())
        except Exception as error:errors.append(error)
    reader=threading.Thread(target=drain,daemon=True);reader.start()
    end=time.monotonic()+timeout
    try:
        while process.poll() is None:
            check_cancel(None if COMMITTING else CANCEL_PATH)
            if time.monotonic()>end:raise TimeoutError('Истекло время выполнения компонента установки')
            time.sleep(.08)
        reader.join(5)
        if reader.is_alive():raise RuntimeError('Процесс не закрыл канал журнала')
        if errors:raise RuntimeError('Не удалось записать журнал: '+str(errors[0]))
        log_event(log,'process.exit','code='+str(process.returncode))
        if process.returncode:raise RuntimeError(f'Команда завершилась с кодом {process.returncode}. Подробности: {log}')
    except BaseException:
        if process.poll() is None:
            if os.name=='nt':
                # Only the child launched here and its children, never the editor.
                subprocess.run([str(Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/taskkill.exe'),
                    '/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    timeout=15,**hidden())
            else:process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        reader.join(5)
        raise
    finally:
        if process.stdout:process.stdout.close()


def prepare_runtime(root,release,log,progress,*,managed=False,wheelhouse=None):
    req=release/('requirements-windows-managed.txt' if managed else requirements_name())
    base=Path(sys.executable).resolve()
    if not supports_version(sys.version_info) or struct.calcsize('P')!=8 or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise RuntimeError('Нужен обычный 64-битный CPython 3.11–3.15, не free-threaded.')
    if managed and (os.name != 'nt' or sys.version_info[:2] != (3, 13)):
        raise RuntimeError('Для встроенных зависимостей нужен CPython 3.13 x64 в Windows.')
    if wheelhouse is not None and (not managed or not wheelhouse.is_dir()):
        raise RuntimeError('Офлайн-каталог зависимостей недоступен.')
    key=hashlib.sha256(req.read_bytes()+str(base).encode()+sys.version.encode()).hexdigest()[:12]
    runtime=root/'runtimes'/f'py{sys.version_info.major}{sys.version_info.minor}-{key}'
    exe=runtime/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not (runtime/'ready.json').is_file():
        # No other release can reference a not-yet-ready runtime.
        if runtime.exists():shutil.rmtree(runtime)
        progress('Создание окружения Python',25)
        execute([base,'-m','venv',runtime],log)
        progress('Установка компонентов',40)
        command=[exe,'-m','pip','--isolated','install','--disable-pip-version-check','--only-binary=:all:','-r',req]
        if managed:
            command.extend(['--require-hashes','--no-deps','--no-cache-dir'])
            if wheelhouse is None:
                command.extend(['--index-url','https://pypi.org/simple'])
        else:
            candidate=SOURCE/'wheelhouse'
            wheelhouse=candidate if candidate.is_dir() else None
        if wheelhouse is not None:
            command.extend(['--no-index','--find-links',wheelhouse])
        execute(command,log)
        (runtime/'base-python.json').write_text(json.dumps({'python':str(base)}),encoding='utf-8')
    progress('Проверка компонентов',78)
    check='from PySide6.QtWidgets import QApplication; from PySide6.QtSvg import QSvgRenderer; import jedi, debugpy'
    if os.name=='nt':check+='; import winpty'
    execute([exe,'-c',check],log,timeout=45)
    # Real instance construction in a temporary isolated profile, no user files touched.
    smoke="import sys,tempfile;sys.path.insert(0,sys.argv[1]);from pathlib import Path;from PySide6.QtWidgets import QApplication;from expertidle.storage import Settings;from expertidle.qtui.design import apply_style;from expertidle.qtui.window import Window;t=tempfile.TemporaryDirectory();a=QApplication([]);apply_style(a);w=Window(Settings(Path(t.name)),restore=False);a.processEvents();w.shutdown();w.deleteLater();a.processEvents();t.cleanup()"
    env=os.environ.copy();env['QT_QPA_PLATFORM']='offscreen';env['PYTHONUTF8']='1'
    execute([exe,'-c',smoke,release],log,timeout=50,env=env)
    atomic_write(runtime/'ready.json',json.dumps({'base':str(base),'requirements':key}).encode())
    return runtime,base



def probe_native_host(root,release,runtime,base,dll,log):
    if os.name!='nt':return
    # Fail before overwriting the installed launcher or activation pointer.
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-NativeCheck-') as tmp:
        temp=Path(tmp);exe=temp/'ExpertIDLE.exe';result=temp/'native-check.json'
        shutil.copyfile(release/'windows/ExpertIDLE.exe',exe)
        shutil.copyfile(release/'windows/host_probe.py',temp/'launch.pyw')
        shutil.copyfile(release/'windows/runtime_host.py',temp/'runtime_host.py')
        from windows.runtime_host import launcher_config
        atomic_write(temp/'launcher.ini',launcher_config(base,dll))
        # Probe imports its local helper but configures the actual candidate runtime.
        state={'base_python':str(base),'runtime':runtime.relative_to(root).as_posix(),
               'release':release.relative_to(root).as_posix()}
        env=os.environ.copy();env['QT_QPA_PLATFORM']='offscreen';env['EXPERTIDLE_CONFIG_DIR']=str(temp/'profile')
        execute([exe,root,json.dumps(state),result],log,timeout=60,env=env)
        data=json.loads(result.read_text(encoding='utf-8'))
        if data.get('status')!='PASS' or Path(data.get('process_image','')).name.lower()!='expertidle.exe':
            raise RuntimeError('Проверка собственного процесса ExpertIDLE не пройдена')
        atomic_write(config_directory()/'native-host-check.json',json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8'))


def register_windows(root,entry,desktop,log):
    if os.name!='nt':return
    import winreg
    exe=root/'ExpertIDLE.exe'
    icon_bytes=(root/'ExpertIDLE.ico').read_bytes()
    icon=root/('ExpertIDLE-'+hashlib.sha256(icon_bytes).hexdigest()[:12]+'.ico')
    atomic_write(icon,icon_bytes)
    key=winreg.CreateKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Uninstall\ExpertIDLE')
    with key:
        values={'DisplayName':'ExpertIDLE','DisplayVersion':entry['version'],'Publisher':'ExpertX_DA','InstallLocation':str(root),'DisplayIcon':str(icon),'UninstallString':f'"{exe}" --uninstall'}
        for name,value in values.items():winreg.SetValueEx(key,name,0,winreg.REG_SZ,value)
        for name in ('NoModify','NoRepair'):winreg.SetValueEx(key,name,0,winreg.REG_DWORD,1)
    # Desktop special-folder resolution respects OneDrive and redirected profiles.
    ps="""$ErrorActionPreference='Stop';$w=New-Object -ComObject WScript.Shell;
$dirs=@((Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'));
if($env:EID_DESKTOP -eq '1'){$dirs+= [Environment]::GetFolderPath('Desktop')};
foreach($dir in $dirs){[IO.Directory]::CreateDirectory($dir)|Out-Null;$s=$w.CreateShortcut((Join-Path $dir 'ExpertIDLE.lnk'));$s.TargetPath=Join-Path $env:EID_ROOT 'ExpertIDLE.exe';$s.WorkingDirectory=$env:EID_ROOT;$s.IconLocation=$env:EID_ICON;$s.Description='ExpertIDLE';$s.Save()}
"""
    import base64
    env=os.environ.copy();env['EID_ROOT']=str(root);env['EID_DESKTOP']='1' if desktop else '0';env['EID_ICON']=str(icon)
    execute(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(ps.encode('utf-16le')).decode()],log,timeout=45,env=env)
    # Refresh Explorer's association cache without deleting it or touching pins.
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000,0,None,None)


def main():
    global CANCEL_PATH,COMMITTING
    parser=argparse.ArgumentParser()
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--package-sha256')
    parser.add_argument('--destination',type=Path,required=True)
    parser.add_argument('--status',type=Path,required=True)
    parser.add_argument('--native-status',type=Path)
    parser.add_argument('--cancel-file',type=Path)
    parser.add_argument('--desktop',action='store_true')
    parser.add_argument('--managed-runtime',action='store_true')
    parser.add_argument('--wheelhouse',type=Path)
    args=parser.parse_args();CANCEL_PATH=args.cancel_file;COMMITTING=False
    directory=config_directory();directory.mkdir(parents=True,exist_ok=True);log=directory/'install.log'
    log_event(log,'session',json.dumps({'installer':__version__,'system':platform.system(),
        'platform':platform.version(),'architecture':platform.machine(),'python':sys.version.split()[0],
        'gui_host':'precompiled-native','dotnet_required':False},ensure_ascii=False))
    def progress(text,percent,status='working'):
        if status=='working' and not COMMITTING:check_cancel(CANCEL_PATH)
        log_event(log,'stage.'+status,text)
        atomic_write(args.status,json.dumps({'message':text,'percent':percent,'status':status,'log':str(log)},ensure_ascii=False).encode('utf-8'))
        write_native_status(args.native_status,status=status,message=text,phase='activate' if COMMITTING else 'prepare',
            percent=percent,log=str(log),cancellable=not COMMITTING and status=='working')
    temp=None;maintenance=None;app_lock=None;transaction=None;activated=False
    try:
        progress('Проверка пакета',5)
        app_lock=InstanceLock(directory)
        root=ensure_install_root(args.destination);maintenance=InstanceLock(root/'.maintenance')
        transaction=LauncherTransaction(root)
        recovery=transaction.recover();log_event(log,'recovery',recovery)
        if recovery=='rolled_back_interrupted_update':
            previous=load_state(root)
            if previous:register_windows(root,previous,bool(previous.get('desktop_shortcut')),log)
        # Check writeability before doing expensive preparation. No active files touched.
        with tempfile.NamedTemporaryFile(prefix='.write-check-',dir=root):pass
        free=shutil.disk_usage(root).free
        if free<64*1024*1024:raise OSError('Недостаточно свободного места: нужно хотя бы 64 МиБ для подготовки пакета.')
        source=args.package
        if args.package_sha256 is not None or source.is_file():
            temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE-update-');source=Path(temp.name)
            extract_archive(args.package,source,expected_sha256=args.package_sha256)
        from expertidle.distribution import verify_directory,sha256
        incoming=verify_directory(source);existing=load_state(root)
        log_event(log,'package',json.dumps({'version':incoming['version'],'manifest_sha256':sha256(source/'release.json')},ensure_ascii=False))
        mode=update_mode(existing['version'] if existing else None,incoming['version'])
        info,release=stage_release(source,root)
        progress('Подготовка ExpertIDLE '+info['version'],20)
        base_directory=Path(sys.executable).resolve().parent
        using_private_python=(base_directory.parent == (directory/'managed-python').resolve()
                              and (base_directory/'expertidle-runtime.sha256').is_file())
        if args.managed_runtime or args.wheelhouse is not None or (
                using_private_python and (release/'requirements-windows-managed.txt').is_file()):
            runtime,base=prepare_runtime(root,release,log,progress,managed=args.managed_runtime,wheelhouse=args.wheelhouse)
        else:
            runtime,base=prepare_runtime(root,release,log,progress)
        native_dll=python_dll_path() if os.name=='nt' else None
        progress('Проверка собственного процесса ExpertIDLE',84)
        probe_native_host(root,release,runtime,base,native_dll,log)
        progress('Подготовка переключения версии',88)
        basew=base.with_name('pythonw.exe') if os.name=='nt' else base
        if not basew.exists():raise RuntimeError('Не найден pythonw.exe. Выберите стандартную установку Python.')
        new_files={dest:(release/src).read_bytes() for src,dest in [
            ('windows/launch.pyw','launch.pyw'),('windows/runtime_host.py','runtime_host.py'),
            ('windows/uninstall_cleanup.py','uninstall_cleanup.py'),('windows/ExpertIDLE.exe','ExpertIDLE.exe'),
            ('assets/ExpertIDLE.ico','ExpertIDLE.ico')]}
        new_files['launcher.ini']=launcher_config(base,native_dll) if native_dll else ('[ExpertIDLE]\nPython='+str(basew)+'\n').encode('utf-16')
        entry={'version':info['version'],'release':release.relative_to(root).as_posix(),
               'runtime':runtime.relative_to(root).as_posix(),'base_python':str(base),'desktop_shortcut':args.desktop}
        if native_dll:entry['python_dll']=str(native_dll)
        check_cancel(CANCEL_PATH)
        transaction.prepare(new_files,entry)
        old=load_state(root)
        COMMITTING=True;progress('Переключение версии. Не закрывайте установщик.',92)
        try:
            transaction.apply(new_files)
            register_windows(root,entry,args.desktop,log)
            activate(root,entry)
            activated=True
        except BaseException:
            log_event(log,'rollback','Restoring complete launcher bundle and activation pointer')
            transaction.rollback()
            if old:
                try:register_windows(root,old,bool(old.get('desktop_shortcut')),log)
                except Exception as restore_error:log_event(log,'rollback.registration',str(restore_error))
            else:
                # A fresh installation must not retain a registration of a failed candidate.
                unregister_failed_install(root,log)
            raise
        try:transaction.finish()
        except OSError as cleanup_error:
            # The active pointer is already committed. Recoverable journal cleanup
            # must not turn a successful activation into a false failure.
            log_event(log,'journal.cleanup.pending',str(cleanup_error))
        try:write_location(directory,root,info['version'])
        except OSError as exc:log_event(log,'location.hint',str(exc))
        progress('ExpertIDLE обновлён' if mode=='update' else 'ExpertIDLE восстановлен' if mode=='repair' else 'ExpertIDLE установлен',100,'done')
        return 0
    except InstallCancelled as exc:
        if transaction and transaction.directory.exists() and not activated:transaction.rollback()
        progress(str(exc),0,'cancelled');return 1223
    except Exception as exc:
        log_event(log,'error',traceback.format_exc())
        progress(str(exc),0,'error');return 1
    finally:
        COMMITTING=False;CANCEL_PATH=None
        if maintenance:maintenance.close()
        if app_lock:app_lock.close()
        if temp:temp.cleanup()


def unregister_failed_install(root,log):
    """Remove only registrations pointing at THIS failed, never-activated root."""
    if os.name!='nt':return
    import winreg
    key_path=r'Software\Microsoft\Windows\CurrentVersion\Uninstall\ExpertIDLE'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_path) as key:
            value=winreg.QueryValueEx(key,'InstallLocation')[0]
        if Path(value).resolve()==root.resolve():winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key_path)
    except FileNotFoundError:pass
    except OSError as exc:log_event(log,'rollback.unregister',str(exc))
    import base64
    script="""$ErrorActionPreference='Stop';$w=New-Object -ComObject WScript.Shell;
$dirs=@((Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'),[Environment]::GetFolderPath('Desktop'));
foreach($d in $dirs){$p=Join-Path $d 'ExpertIDLE.lnk';if(Test-Path -LiteralPath $p){$s=$w.CreateShortcut($p);if($s.TargetPath -eq (Join-Path $env:EID_ROOT 'ExpertIDLE.exe')){Remove-Item -LiteralPath $p}}}
"""
    env=os.environ.copy();env['EID_ROOT']=str(root)
    try:execute(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode()],log,timeout=45,env=env)
    except Exception as exc:log_event(log,'rollback.shortcuts',str(exc))
    # No arbitrary user-pinned shortcut or global icon cache is touched.

if __name__=='__main__':raise SystemExit(main())
