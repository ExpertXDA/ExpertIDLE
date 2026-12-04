"""Print local runtime diagnostics without running user projects."""
import importlib.metadata
import importlib.util
import os
import platform
from pathlib import Path
import shutil
import sys
print('ExpertIDLE Qt diagnostics')
print('OS:',platform.platform());print('Python:',sys.version);print('Executable:',sys.executable)
for package in ['PySide6-Essentials','shiboken6','jedi','debugpy','pywinpty']:
    try:print(package,importlib.metadata.version(package))
    except importlib.metadata.PackageNotFoundError:print(package,'NOT INSTALLED')
print('Git:',shutil.which('git'));print('Base interpreter:',os.environ.get('EXPERTIDLE_BASE_PYTHON'))
try:
    from PySide6.QtCore import qVersion
    print('Qt:',qVersion())
except Exception as exc:print('Qt import error:',repr(exc))
from expertidle.storage import config_directory
print('Profile:',config_directory())
log=config_directory()/'startup-qt.log'
if log.exists():print('\nLast startup log:\n'+log.read_text(encoding='utf-8',errors='replace')[-10000:])
