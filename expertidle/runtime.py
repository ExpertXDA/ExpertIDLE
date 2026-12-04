"""Interpreter helpers shared by GUI, workers and the installer."""
from __future__ import annotations
import os
from pathlib import Path
import sys

def console_python(executable=None):
    path=Path(executable or sys.executable)
    if path.name.casefold()=="pythonw.exe":
        candidate=path.with_name("python.exe")
        if candidate.is_file():return str(candidate)
    return str(path)

def supports_version(version):
    return (3,11)<=tuple(version[:2])<=(3,15)

def requirements_name(version=None):
    version=tuple(version or sys.version_info[:2])
    if not supports_version(version):raise RuntimeError("Поддерживается CPython 3.11–3.15 (64 бит, стандартная сборка с GIL).")
    return "requirements-py315.txt" if version >= (3,15) else "requirements.txt"
