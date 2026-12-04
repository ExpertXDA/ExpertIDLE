"""Temporary C test libraries; never shipped with the application.

The paint adapter remains a Qt raster test double even when compiled on Windows.
"""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def unload_shared(library):
    """Windows cannot delete a still-mapped DLL; call after all test callbacks."""
    if os.name == 'nt':
        import ctypes
        free = ctypes.windll.kernel32.FreeLibrary
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_int
        if not free(library._handle):raise ctypes.WinError()
        library._handle = 0


def build_shared(source, destination, exports, *, paint_adapter=False):
    source, destination = Path(source), Path(destination)
    if os.name != 'nt':
        args = ['clang', '-shared', '-fPIC', '-fshort-wchar', '-O2', '-Wall', '-Wextra', '-Werror']
        if paint_adapter:
            args += ['-fvisibility=hidden', '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections']
        subprocess.run([*args, str(source), '-o', str(destination)], check=True, capture_output=True)
        return destination
    from tools.native_toolchain import compile_c, toolchain
    from tools.build_windows_launchers import libraries
    from tools.build_native_setup import EXPORTS
    obj = destination.with_suffix('.obj')
    compile_c(source, obj, ['EID_TEST_NO_IMPORT=1'])
    support = destination.with_name('test-freestanding.obj')
    compile_c(ROOT / 'windows/native/freestanding.c', support)
    libs = libraries(destination.parent, EXPORTS)
    subprocess.run([toolchain()['linker'], '/dll', '/noentry', '/nodefaultlib',
                    '/machine:x64', '/opt:ref', '/out:' + str(destination),
                    *['/export:' + name for name in exports], str(obj), str(support), *libs],
                   check=True, capture_output=True)
    return destination
