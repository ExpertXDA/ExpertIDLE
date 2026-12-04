"""Private in-process CPython bootstrap for the branded Windows GUI host.

No system interpreter is modified. The selected private venv supplies packages;
child workers continue to use its REAL python.exe, not the GUI executable.
"""
from __future__ import annotations
import configparser
import io
import json
import os
from pathlib import Path
import site
import subprocess
import sys
import tempfile

def atomic_write(path: Path, data: bytes) -> None:
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd, temporary=tempfile.mkstemp(prefix=".host-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)



def python_dll_path() -> Path:
    """Exact loaded CPython DLL, never a search for a guessed DLL via PATH."""
    if os.name != 'nt':
        raise RuntimeError('PythonDLL discovery is Windows-only')
    import ctypes
    from ctypes import wintypes
    get = ctypes.WinDLL('kernel32', use_last_error=True).GetModuleFileNameW
    get.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    get.restype = wintypes.DWORD
    value = ctypes.create_unicode_buffer(32768)
    size = get(sys.dllhandle, value, len(value))
    if not size or size >= len(value):
        raise OSError(ctypes.get_last_error(), 'Не найден путь библиотеки Python')
    path = Path(value.value).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def launcher_config(base_python: Path, dll: Path) -> bytes:
    # INI quoted values retain literal semicolon/Unicode/spaces in paths.
    # Newline and quotes are not legal in these Windows path fields.
    values = {'Python': str(base_python), 'PythonDLL': str(dll)}
    for value in values.values():
        if any(ch in value for ch in '\r\n\0"'):
            raise ValueError('Некорректный путь интерпретатора')
    return ('[ExpertIDLE]\n' + ''.join(k+'="'+v+'"\n' for k,v in values.items())).encode('utf-16')


def write_launcher_config(root: Path, base: Path, dll: Path) -> None:
    atomic_write(root/'launcher.ini', launcher_config(base, dll))


def discover_dll(base: Path) -> Path:
    """Maintenance-only: identify the old base for rollback without guessing."""
    code = ('import ctypes,json,sys;from ctypes import wintypes;'
            'f=ctypes.WinDLL("kernel32").GetModuleFileNameW;'
            'f.argtypes=[wintypes.HMODULE,wintypes.LPWSTR,wintypes.DWORD];'
            'f.restype=wintypes.DWORD;b=ctypes.create_unicode_buffer(32768);'
            'n=f(sys.dllhandle,b,len(b));assert 0<n<len(b);print(json.dumps(b.value))')
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    result = subprocess.run([str(base), '-I', '-c', code], capture_output=True,
                            text=True, encoding='utf-8', timeout=20, check=True, **flags)
    dll = Path(json.loads(result.stdout)).resolve()
    if not dll.is_file(): raise FileNotFoundError(dll)
    return dll


def configure_runtime(root: Path, state: dict, *, windows: bool | None = None) -> tuple[Path,Path]:
    """Configure imports/worker paths before Qt imports, in the current PID.

    `-I -S` prevents ambient PYTHONPATH/user .pth files during interpreter startup.
    Only the selected, installer-managed private site-packages are then enabled.
    """
    windows = os.name == 'nt' if windows is None else windows
    root = root.resolve()
    runtime = (root/state['runtime']).resolve()
    release = (root/state['release']).resolve()
    for path, prefix in [(runtime, 'runtimes'), (release, 'versions')]:
        if not path.is_relative_to(root/prefix) or not path.is_dir():
            raise RuntimeError('Неверный каталог активной установки')
    base = Path(state['base_python']).resolve()
    binary = runtime/('Scripts/python.exe' if windows else 'bin/python')
    packages = runtime/('Lib/site-packages' if windows else f'lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages')
    if not binary.is_file() or not packages.is_dir() or not base.is_file():
        raise RuntimeError('Окружение ExpertIDLE повреждено. Выполните восстановление установщиком.')
    if windows:
        # A mismatch must fail clearly, never import extension modules for another ABI.
        cfg = (runtime/'pyvenv.cfg').read_text(encoding='utf-8')
        version = next((x.split('=',1)[1].strip() for x in cfg.splitlines() if x.partition('=')[0].strip()=='version'), '')
        if not version.startswith(f'{sys.version_info.major}.{sys.version_info.minor}.'):
            raise RuntimeError('Версия Python и окружение не совпадают. Восстановите установку.')
    sys.prefix = sys.exec_prefix = str(runtime)
    sys.executable = str(binary)
    sys._base_executable = str(base)
    site.ENABLE_USER_SITE = False
    # Keep only interpreter stdlib search paths and this explicitly trusted venv.
    sys.path[:] = [p for p in sys.path if p and 'site-packages' not in p and 'dist-packages' not in p]
    site.addsitedir(str(packages))
    sys.path.insert(0, str(release))
    os.environ.update(EXPERTIDLE_INSTALL_ROOT=str(root), EXPERTIDLE_BASE_PYTHON=str(base),
                      PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    return release,binary


def run_in_process(root: Path, state: dict, arguments: list[str], profile: Path) -> int:
    import runpy
    release, binary = configure_runtime(root,state)
    os.chdir(release)
    sys.argv = [str(release/'run.py'),*arguments]
    # GUI hosts have no console stdio. Persist native/bootstrap errors before Qt.
    with (profile/'launcher.log').open('a',encoding='utf-8',buffering=1) as log:
        oldout,olderr = sys.stdout,sys.stderr
        sys.stdout=sys.stderr=log
        try:
            runpy.run_path(str(release/'run.py'),run_name='__main__')
            return 0
        except SystemExit as exc:
            return exc.code if isinstance(exc.code,int) else (0 if exc.code is None else 1)
        finally: sys.stdout,sys.stderr=oldout,olderr
