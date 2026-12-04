"""First-party PE builds with LLVM or an installed x64 MSVC toolchain.

Build-time only. The shipped native programs retain their Win32-only imports.
"""
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess


@lru_cache(maxsize=1)
def toolchain():
    compiler, linker = shutil.which('clang'), shutil.which('lld-link')
    if compiler and linker:
        return {'compiler': compiler, 'linker': linker, 'kind': 'llvm'}
    if os.name == 'nt':
        candidates = []
        cl = shutil.which('cl')
        if cl:candidates.append(Path(cl).parent)
        finder = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
        if finder.is_file():
            result = subprocess.run([str(finder), '-latest', '-products', '*',
                                     '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                                     '-property', 'installationPath', '-utf8'],
                                    capture_output=True, text=True, encoding='utf-8', timeout=10, check=True)
            if result.stdout.strip():
                directory = Path(result.stdout.strip()) / 'VC/Tools/MSVC'
                if directory.is_dir():
                    versions = sorted(directory.iterdir(), reverse=True)
                    candidates.extend(version / 'bin/Hostx64/x64' for version in versions)
        for directory in candidates:
            if (directory / 'cl.exe').is_file() and (directory / 'link.exe').is_file():
                return {'compiler': str(directory / 'cl.exe'),
                        'linker': str(directory / 'link.exe'), 'kind': 'msvc'}
    raise RuntimeError('Native build requires clang + lld-link, or installed Visual Studio x64 C++ tools.')


def compile_c(source, target, defines=()):
    chain = toolchain()
    if chain['kind'] == 'llvm':
        args = [chain['compiler'], '--target=x86_64-pc-windows-msvc', '-Wall', '-Wextra', '-Werror',
                '-O2', '-ffreestanding', '-fno-stack-protector', '-fno-builtin',
                *['-D' + value for value in defines], '-c', str(source), '-o', str(target)]
    else:
        args = [chain['compiler'], '/nologo', '/std:c11', '/W4', '/WX', '/O2', '/GS-', '/Zl', '/utf-8',
                *['/D' + value for value in defines], '/c', str(source), '/Fo' + str(target)]
    subprocess.run(args, check=True)


def link_executable(target, objects):
    objects = list(objects)
    if toolchain()['kind'] == 'msvc':
        support = Path(objects[0]).parent / 'freestanding.obj'
        compile_c(Path(__file__).resolve().parents[1] / 'windows/native/freestanding.c', support)
        objects.append(support)
    subprocess.run([toolchain()['linker'], '/entry:start', '/subsystem:windows', '/nodefaultlib',
                    '/machine:x64', '/dynamicbase', '/nxcompat', '/Brepro',
                    '/out:' + str(target), *map(str, objects)], check=True)


def import_library(definition, target):
    subprocess.run([toolchain()['linker'], '/lib', '/def:' + str(definition),
                    '/machine:x64', '/out:' + str(target)], check=True)
