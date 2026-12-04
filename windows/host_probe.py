"""Installer-time native-host probe; no project/profile and no visible window.

Executed by the actual ExpertIDLE.exe in a disposable directory before activation.
The JSON does not claim taskbar, DPI, or artistic approval.
"""
from __future__ import annotations
import ctypes
import json
import os
from pathlib import Path
import sys
from ctypes import wintypes

root=Path(sys.argv[1]).resolve()
state=json.loads(sys.argv[2])
output=Path(sys.argv[3])
sys.path.insert(0,str(Path(__file__).resolve().parent))
import runtime_host
release,binary=runtime_host.configure_runtime(root,state)
get=ctypes.WinDLL('kernel32',use_last_error=True).GetModuleFileNameW
get.argtypes=[wintypes.HMODULE,wintypes.LPWSTR,wintypes.DWORD];get.restype=wintypes.DWORD
buf=ctypes.create_unicode_buffer(32768);n=get(None,buf,len(buf));assert 0<n<len(buf)
assert Path(buf.value).name.lower()=='expertidle.exe', buf.value
from PySide6.QtWidgets import QApplication,QWidget
app=QApplication([]);w=QWidget();w.resize(240,120);w.show();app.processEvents()
assert w.grab().width()==240
record={'status':'PASS','pid':os.getpid(),'process_image':buf.value,'python_executable':sys.executable,
        'prefix':sys.prefix,'version':sys.version,'qt_constructed':True,'native_host':True,
        'taskbar_visual':'NOT_RUN','test_profile':'temporary','dwm_visual':'NOT_RUN'}
output.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
w.close()
