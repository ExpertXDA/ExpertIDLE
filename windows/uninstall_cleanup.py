"""Explicit uninstall cleanup, copied to a unique temporary folder before use.

Waits for the owning host process to exit; never terminates a process. Refuses to
remove a root without the exact marker checksum captured after confirmation.
No user profile or project outside the install root is traversed.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time


def validate_root(root: Path, expected: str) -> Path:
    if root.is_symlink(): raise ValueError('Symbolic install root rejected')
    root=root.resolve()
    if root == Path(root.anchor) or root == Path.home() or len(root.parts)<3:
        raise ValueError('Unsafe installation root')
    marker=root/'.expertidle-install.json'
    data=marker.read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected or json.loads(data).get('product')!='ExpertIDLE':
        raise ValueError('Installation marker changed; cleanup cancelled')
    return root


def wait_for_host(pid: int) -> None:
    if os.name!='nt':raise RuntimeError('Native cleanup is Windows-only')
    if pid<=0 or pid==os.getpid():raise ValueError('Invalid owner PID')
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
    handle=kernel.OpenProcess(0x00100000,False,pid)
    if not handle:
        if ctypes.get_last_error()==87:return  # already exited
        raise OSError(ctypes.get_last_error(),'Cannot wait for owner')
    try:
        if kernel.WaitForSingleObject(handle,120000)!=0:raise TimeoutError('Owner did not exit; cleanup cancelled')
    finally:kernel.CloseHandle(handle)


def main():
    root=Path(sys.argv[1]);expected=sys.argv[3]
    validate_root(root,expected);wait_for_host(int(sys.argv[2]));validate_root(root,expected)
    shutil.rmtree(root)
    here=Path(__file__).resolve()
    print('ExpertIDLE removed; user profile retained.')
    if here.parent.name.startswith('ExpertIDLE-Uninstall-'):
        here.unlink(missing_ok=True)
        try:here.parent.rmdir()
        except OSError:pass
    return 0

if __name__=='__main__':raise SystemExit(main())
