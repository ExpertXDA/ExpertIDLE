"""Create a private runtime, install declared packages with consent, then start Qt.
Never writes to the system interpreter or installs packages with administrator rights.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import struct
import sysconfig
from expertidle.runtime import requirements_name,supports_version

ROOT=Path(__file__).resolve().parent
RUNTIME=ROOT/f'.runtime-py{sys.version_info.major}{sys.version_info.minor}'


def runtime_python():
    return RUNTIME/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def run_logged(command,log,env=None):
    with log.open('a',encoding='utf-8') as stream:
        stream.write('\nCOMMAND: '+repr(command)+'\n');stream.flush()
        process=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,text=True,encoding='utf-8',errors='replace')
        for line in process.stdout:
            print(line,end='',flush=True);stream.write(line);stream.flush()
        result=process.wait()
    if result:raise RuntimeError(f'Команда завершилась с кодом {result}. Журнал: {log}')


def check_runtime(executable):
    if not executable.exists():return False
    expected='6.12.0' if sys.version_info[:2]>=(3,15) else '6.10.1'
    check=f'from PySide6.QtWidgets import QApplication; import PySide6,jedi,debugpy; assert PySide6.__version__=={expected!r}'
    if os.name=='nt':check+='; import winpty'
    try:
        result=subprocess.run([str(executable),'-c',check],capture_output=True,text=True,timeout=20)
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--install-only',action='store_true');parser.add_argument('--yes',action='store_true')
    parser.add_argument('--self-test',action='store_true');parser.add_argument('--visual',action='store_true');parser.add_argument('--diagnostics',action='store_true')
    parser.add_argument('--no-install',action='store_true');args,files=parser.parse_known_args()
    if not supports_version(sys.version_info) or struct.calcsize('P')!=8 or sysconfig.get_config_var('Py_GIL_DISABLED'):raise RuntimeError('Нужен обычный CPython 3.11–3.15.')
    python=runtime_python();log=ROOT/'install.log';base=str(Path(sys.executable).resolve())
    if args.diagnostics:
        executable=python if python.exists() else Path(sys.executable)
        return subprocess.call([str(executable),str(ROOT/'diagnostics.py')],cwd=ROOT)
    base_file=RUNTIME/'base-python.json'
    if base_file.exists():
        try:base=json.loads(base_file.read_text(encoding='utf-8'))['python']
        except (OSError,ValueError,KeyError):pass
    if not check_runtime(python):
        if args.no_install:raise RuntimeError('Qt runtime отсутствует. Запусти SETUP_ExpertIDLE.cmd.')
        print('ExpertIDLE Qt: первый запуск.\nБудет создана отдельная папка окружения рядом с программой.\nИз PyPI загрузятся Qt, Jedi, debugpy и (на Windows) pywinpty.\nУстановленный Python и обычный IDLE не изменяются. Требуется интернет.\n')
        if not args.yes:
            answer=input('Установить зависимости? [Y/N]: ').strip().lower()
            if answer not in {'y','yes','д','да'}:return 1
        # Use the same proven OS lock implementation, independent of the GUI.
        from expertidle.recovery import InstanceLock
        lock=InstanceLock(ROOT/'.setup-lock')
        try:
            if not python.exists():
                run_logged([sys.executable,'-m','venv',str(RUNTIME)],log)
                base_file.write_text(json.dumps({'python':base}),encoding='utf-8')
            command=[str(python),'-m','pip','install','--disable-pip-version-check','--only-binary=:all:','-r',str(ROOT/requirements_name())]
            wheelhouse=ROOT/'wheelhouse'
            if wheelhouse.is_dir():command.extend(['--no-index','--find-links',str(wheelhouse)])
            run_logged(command,log)
            if not check_runtime(python):raise RuntimeError('Пакеты установлены, но импорт Qt не удался. Запусти DIAGNOSTICS.cmd.')
        finally:lock.close()
    if args.install_only:return 0
    if args.visual:
        probe=subprocess.run([str(python),'-c','import PIL'],capture_output=True)
        if probe.returncode:run_logged([str(python),'-m','pip','install','--disable-pip-version-check','--only-binary=:all:','-r',str(ROOT/'requirements-test.txt')],log)
    env=os.environ.copy();env.setdefault('EXPERTIDLE_BASE_PYTHON',base);env['PYTHONUTF8']='1';env['PYTHONIOENCODING']='utf-8'
    if args.diagnostics:command=[str(python),str(ROOT/'diagnostics.py')]
    elif args.self_test:command=[str(python),str(ROOT/'tools'/'run_tests.py'),'--gui']
    elif args.visual:command=[str(python),str(ROOT/'tools'/'visual_check.py')]
    else:
        gui_python=python.with_name('pythonw.exe') if os.name=='nt' else python
        command=[str(gui_python),str(ROOT/'run.py'),*files]
        if os.name=='nt':
            from expertidle.storage import config_directory
            folder=config_directory();folder.mkdir(parents=True,exist_ok=True)
            with (folder/'launcher.log').open('a',encoding='utf-8') as stream:
                subprocess.Popen(command,cwd=ROOT,env=env,stdout=stream,stderr=stream,creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
    return subprocess.call(command,cwd=ROOT,env=env)


if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,RuntimeError,ValueError,EOFError) as exc:
        print('\nExpertIDLE:',exc,file=sys.stderr);raise SystemExit(1)
