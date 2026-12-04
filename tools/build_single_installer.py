"""Cross-build a small, self-contained GUI bootstrap around one .eidupdate.

Requires clang + lld-link or Windows MSVC, not PyInstaller. Successful cross-build
is NOT Windows execution. The EXE uses online dependency installation only when
its reusable runtime does not exist. No fonts or third-party binaries embedded.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import re
import zipfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from expertidle.distribution import inspect_archive
from tools.build_windows_launchers import entry
from tools.native_toolchain import compile_c,link_executable


def resource_data(ico: bytes, payload: bytes, bootstrap: bytes, host_binary: bytes = b"", host_manifest: bytes = b"") -> bytes:
    count=struct.unpack_from('<H',ico,4)[0]
    if not 1 <= count <= 32:raise ValueError('Invalid ICO')
    data=entry(0,0,b''); group=struct.pack('<HHH',0,1,count)
    for i in range(count):
        width,height,colours,unused,planes,bits,size,offset=struct.unpack_from('<BBBBHHII',ico,6+16*i)
        image=ico[offset:offset+size]
        if len(image)!=size:raise ValueError('Truncated icon')
        data+=entry(3,i+1,image)
        group+=struct.pack('<BBBBHHIH',width,height,colours,0,planes,bits,size,i+1)
    manifest=b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0"><trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo><application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings><dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness></windowsSettings></application></assembly>'''
    return data+entry(14,1,group)+entry(24,1,manifest)+entry(10,200,payload)+entry(10,201,bootstrap)+entry(10,202,host_binary)+entry(10,203,ico)+entry(10,204,host_manifest)


def offline_bundle(inputs: Path, path: Path) -> bytes:
    spec = json.loads((ROOT/'windows/managed-python.json').read_text(encoding='utf-8'))
    archive = inputs/'python.zip'
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != spec['sha256']:
            raise ValueError('Private CPython archive differs from the pinned Python.org hash')
    expected = {}
    for line in (ROOT/'requirements-windows-managed.txt').read_text(encoding='utf-8').splitlines():
        if line and not line.startswith('#'):
            name, version, digest = re.fullmatch(r'([\w-]+)==([\d.]+) --hash=sha256:([a-f0-9]{64})', line).groups()
            expected[(name.lower().replace('-','_'),version)] = digest
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as out:
        out.write(archive, 'python.zip')
        for wheel in sorted((inputs/'wheelhouse').glob('*.whl')):
            name, version, _ = wheel.name.lower().split('-', 2)
            with wheel.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if expected.pop((name,version), None) != digest:
                raise ValueError(f'Unexpected wheel or wrong SHA-256: {wheel.name}')
            out.write(wheel, 'wheelhouse/'+wheel.name)
    if expected:
        raise ValueError(f'Missing managed-runtime wheels: {sorted(expected)}')
    return path.read_bytes()


def build(package: Path, destination: Path, *, mode='legacy', inputs=None) -> dict:
    mode_number = {'legacy':0,'online':1,'offline':2}[mode]
    info=inspect_archive(package)
    blob=package.read_bytes();digest=hashlib.sha256(blob).hexdigest()
    template=(ROOT/'windows/setup_extract.ps1.in').read_text(encoding='utf-8')
    bootstrap=template.replace('@@SHA256@@',digest).encode('utf-8-sig')
    resources=resource_data((ROOT/'assets/ExpertIDLE.ico').read_bytes(),blob,bootstrap,(ROOT/'windows/ExpertIDLE.SetupHost.exe').read_bytes(),(ROOT/'windows/host.manifest').read_bytes())
    from tools.version_resource import version_info
    builddir=ROOT/'windows/build-single';builddir.mkdir(exist_ok=True)
    bundled = offline_bundle(inputs, builddir/'bundled-runtime.zip') if mode_number == 2 else b''
    if bundled:
        resources += entry(10,205,bundled)
    if mode_number:
        resources += entry(10,206,mode.encode('ascii'))
    resources+=entry(16,1,version_info(info['version'],destination.name,'ExpertIDLE Setup'))
    (builddir/'setup.res').write_bytes(resources)
    from tools.build_native_setup import EXPORTS
    def array(name,blob):
        return 'static const unsigned char '+name+'[32]={'+','.join(str(b) for b in hashlib.sha256(blob).digest())+'};\n'
    (builddir/'expected_hashes.h').write_text(array('EID_HOST_HASH',(ROOT/'windows/ExpertIDLE.SetupHost.exe').read_bytes())+array('EID_SCRIPT_HASH',bootstrap)+array('EID_PAYLOAD_HASH',blob)+(array('EID_RUNTIME_HASH',bundled) if bundled else ''))
    from tools.build_windows_launchers import libraries
    libs=libraries(builddir,EXPORTS)
    obj=builddir/'setup.obj'
    compile_c(ROOT/'windows/native/setup_host.c',obj,['EID_SINGLE_INSTALLER=1',f'EID_VERSION=L"{info["version"]}"',f'EID_RUNTIME_MODE={mode_number}'])
    link_executable(destination,[obj,*libs,builddir/'setup.res'])
    result={'version':info['version'],'installer':str(destination),'mode':mode,'size':destination.stat().st_size,'package_sha256':digest,'sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),'windows_execution':'NOT_RUN','signed':False}
    print(json.dumps(result,ensure_ascii=False,indent=2));return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('package',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--mode',choices=('legacy','online','offline'),default='legacy')
    p.add_argument('--runtime-input',type=Path)
    a=p.parse_args()
    if a.mode == 'offline' and a.runtime_input is None:
        p.error('--runtime-input is required in offline mode')
    build(a.package,a.output,mode=a.mode,inputs=a.runtime_input)
