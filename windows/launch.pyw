"""Stable GUI launcher. This file lives at the installed application's root."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback
import time
import tempfile
import hashlib

ROOT=Path(__file__).resolve().parent
# Private installer-owned helper, independent of the active release for rollback.
sys.path.insert(0,str(ROOT))
def load_runtime_host():
    try:
        import runtime_host
    except ImportError:
        # A pre-qt.14 update worker only copies launch.pyw, EXE and icon.
        # Load the first-party helper from the hash-verified activated release.
        import importlib.util
        saved=json.loads((ROOT/'current.json').read_text(encoding='utf-8'))
        active=(ROOT/saved['release']).resolve()
        if not active.is_relative_to(ROOT/'versions'):raise RuntimeError('Неверный путь установленной версии')
        spec=importlib.util.spec_from_file_location('_expertidle_runtime_host',active/'windows/runtime_host.py')
        runtime_host=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime_host)
    return runtime_host

def message(text,error=False,confirm=False):
    if os.name=='nt':
        import ctypes
        return ctypes.windll.user32.MessageBoxW(None,str(text),'ExpertIDLE', (0x24 if confirm else 0x10 if error else 0x40))
    print(text);return 6

def checked_path(relative,prefix):
    path=(ROOT/relative).resolve()
    if not path.is_relative_to(ROOT/prefix) or not path.exists():raise RuntimeError('Не найдены файлы установки. Запустите установщик ещё раз.')
    return path

def main():
    global runtime_host
    runtime_host=load_runtime_host()
    if '--prepare-native-host' in sys.argv:
        # Migration is installation metadata only. It never imports Qt, executes
        # a user file, opens a project, or starts a second GUI process.
        raw=(ROOT/'current.json').read_bytes();saved=json.loads(raw)
        active=checked_path(saved['release'],'versions')
        dll=runtime_host.python_dll_path();base=Path(saved['base_python'])
        for filename in ('runtime_host.py','uninstall_cleanup.py'):
            runtime_host.atomic_write(ROOT/filename,(active/'windows'/filename).read_bytes())
        if (ROOT/'current.json').read_bytes()!=raw:raise RuntimeError('Установка изменилась во время перехода; повторите запуск.')
        runtime_host.write_launcher_config(ROOT,base,dll)
        return 0
    state=json.loads((ROOT/'current.json').read_text(encoding='utf-8'));release=checked_path(state['release'],'versions')
    sys.path.insert(0,str(release))
    from expertidle.storage import config_directory
    from expertidle.recovery import InstanceLock
    profile=config_directory();profile.mkdir(parents=True,exist_ok=True)
    if '--uninstall' in sys.argv:
        if message('Удалить ExpertIDLE?\n\nБудут удалены файлы программы и её окружения Python. Настройки, восстановленные вкладки и проекты вне папки установки останутся.\n\nПапка программы: '+str(ROOT),confirm=True)!=6:return 0
        lock=InstanceLock(profile)
        try:
            if json.loads((ROOT/'.expertidle-install.json').read_text()).get('product')!='ExpertIDLE':raise RuntimeError('Неизвестная папка установки. Удаление отменено.')
            if os.name=='nt':
                import winreg,base64
                try:winreg.DeleteKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Uninstall\ExpertIDLE')
                except FileNotFoundError:pass
                script="$w=New-Object -ComObject WScript.Shell;$dirs=@((Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'),[Environment]::GetFolderPath('Desktop'));foreach($d in $dirs){$p=Join-Path $d 'ExpertIDLE.lnk';if(Test-Path -LiteralPath $p){$s=$w.CreateShortcut($p);if($s.TargetPath -eq (Join-Path $env:EID_ROOT 'ExpertIDLE.exe')){Remove-Item -LiteralPath $p}}}"
                env=os.environ.copy();env['EID_ROOT']=str(ROOT)
                subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode()],env=env,creationflags=subprocess.CREATE_NO_WINDOW,timeout=30,check=True)
            if os.name=='nt' and os.environ.get('EXPERTIDLE_NATIVE_HOST')=='1':
                # Windows cannot delete the currently mapped EXE. A small external
                # helper waits for this PID, validates the marker again, then removes
                # ONLY this installation. No process is killed, profile is untouched.
                temp=Path(tempfile.mkdtemp(prefix='ExpertIDLE-Uninstall-'))
                worker=temp/'cleanup.py';shutil.copyfile(ROOT/'uninstall_cleanup.py',worker)
                expected=hashlib.sha256((ROOT/'.expertidle-install.json').read_bytes()).hexdigest()
                with (profile/'uninstall.log').open('a',encoding='utf-8') as log:
                    subprocess.Popen([state['base_python'], '-I', str(worker), str(ROOT),
                                      str(os.getpid()),expected],cwd=str(temp),stdout=log,stderr=log,
                                      creationflags=subprocess.CREATE_NO_WINDOW)
                # Return immediately: the cleanup helper is waiting for this PID.
            else:
                shutil.rmtree(ROOT);message('ExpertIDLE удалён. Пользовательские данные сохранены.')
            return 0
        finally:lock.close()
    if '--rollback' in sys.argv:
        deadline=time.monotonic()+10
        while True:
            try:lock=InstanceLock(profile);break
            except RuntimeError:
                if time.monotonic()>=deadline:raise
                time.sleep(.15)
        try:
            from expertidle.distribution import rollback
            state=rollback(ROOT);release=checked_path(state['release'],'versions')
            if os.name=='nt':
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Uninstall\ExpertIDLE',0,winreg.KEY_SET_VALUE) as key:winreg.SetValueEx(key,'DisplayVersion',0,winreg.REG_SZ,state['version'])
        finally:lock.close()
        if os.name=='nt' and os.environ.get('EXPERTIDLE_NATIVE_HOST')=='1':
            # Rollback can select a different Python minor version; a loaded DLL
            # cannot be swapped. Persist the matching host target and relaunch our EXE.
            base=Path(state['base_python']);dll=Path(state['python_dll']) if state.get('python_dll') else runtime_host.discover_dll(base)
            runtime_host.write_launcher_config(ROOT,base,dll)
            subprocess.Popen([str(ROOT/'ExpertIDLE.exe'),*[x for x in sys.argv[1:] if x!='--rollback']],
                             cwd=str(ROOT),creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
    if os.name=='nt' and os.environ.get('EXPERTIDLE_NATIVE_HOST')=='1':
        return runtime_host.run_in_process(ROOT,state,sys.argv[1:],profile)
    runtime=checked_path(state['runtime'],'runtimes');python=runtime/('Scripts/pythonw.exe' if os.name=='nt' else 'bin/python')
    if not python.is_file():raise RuntimeError('Не найдено окружение Python. Запустите установщик для восстановления.')
    env=os.environ.copy();env.update(EXPERTIDLE_INSTALL_ROOT=str(ROOT),EXPERTIDLE_BASE_PYTHON=state['base_python'],PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
    with (profile/'launcher.log').open('a',encoding='utf-8') as log:
        subprocess.Popen([str(python),str(release/'run.py'),*[x for x in sys.argv[1:] if x!='--rollback']],cwd=str(release),env=env,stdout=log,stderr=log,**flags)
    return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as exc:
        log=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'ExpertIDLE'/'launcher-error.log';log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('a',encoding='utf-8') as f:traceback.print_exc(file=f)
        message(str(exc)+'\n\nЖурнал: '+str(log),error=True)
