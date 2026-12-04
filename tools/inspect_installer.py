"""Read a real PE resource tree and verify the shipped embedded update.
Structural inspection only: it does not emulate Windows or run PowerShell.
"""
from __future__ import annotations
import argparse,hashlib,json,struct,sys,tempfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from expertidle.distribution import inspect_archive


def resources(path:Path):
    raw=path.read_bytes()
    if raw[:2]!=b'MZ':raise ValueError('No DOS header')
    pe=struct.unpack_from('<I',raw,0x3c)[0]
    if raw[pe:pe+4]!=b'PE\0\0':raise ValueError('No PE signature')
    machine,count,stamp,sym,nsyms,opt_size,flags=struct.unpack_from('<HHIIIHH',raw,pe+4)
    if machine!=0x8664:raise ValueError('Not Windows x64')
    opt=pe+24
    if struct.unpack_from('<H',raw,opt)[0]!=0x20b:raise ValueError('Not PE32+')
    if struct.unpack_from('<H',raw,opt+68)[0]!=2:raise ValueError('Not GUI subsystem')
    rva,size=struct.unpack_from('<II',raw,opt+112+16)
    sections=[]
    for n in range(count):
        off=opt+opt_size+n*40;vsize,vrva,filesize,fileoff=struct.unpack_from('<IIII',raw,off+8)
        sections.append((vrva,filesize,fileoff))
    def offset(address,length=1):
        for start,size,base in sections:
            if start<=address and address+length<=start+size:return base+address-start
        raise ValueError('Resource RVA outside section')
    base=offset(rva);found={}
    def walk(relative,keys=()):
        if len(keys)>3:raise ValueError('Invalid resource depth')
        pos=base+relative
        named,ids=struct.unpack_from('<HH',raw,pos+12)
        if named+ids>1024:raise ValueError('Excessive resource count')
        for i in range(named+ids):
            key,target=struct.unpack_from('<II',raw,pos+16+i*8)
            if key&0x80000000:raise ValueError('Unexpected named resource')
            if target&0x80000000:walk(target&0x7fffffff,keys+(key,))
            else:
                data_rva,data_len,cp,reserved=struct.unpack_from('<IIII',raw,base+target)
                if data_len>300*1024*1024:raise ValueError('Resource too big')
                off=offset(data_rva,data_len);found[keys+(key,)]=raw[off:off+data_len]
    walk(0)
    return found


def inspect(executable:Path,package:Path|None=None):
    items=resources(executable)
    embedded=items[(10,200,0x409)];script=items[(10,201,0x409)].decode('utf-8-sig')
    if package is not None and embedded!=package.read_bytes():raise ValueError('Embedded update differs from released package')
    sha=hashlib.sha256(embedded).hexdigest()
    mode = items.get((10,206,0x409),b'legacy').decode('ascii')
    runtime = items.get((10,205,0x409))
    if mode not in ('legacy','online','offline') or bool(runtime) != (mode == 'offline'):
        raise ValueError('Installer mode and runtime resource disagree')
    if "$expected='"+sha+"'" not in script:raise ValueError('Bootstrap hash mismatch')
    if '@@SHA256@@' in script:raise ValueError('Unexpanded bootstrap')
    host=items[(10,202,0x409)]
    if host!=(ROOT/'windows/ExpertIDLE.SetupHost.exe').read_bytes():raise ValueError('Precompiled GUI-host mismatch')
    if host[:2]!=b'MZ':raise ValueError('Host must be a compiled PE, not source')
    if items[(10,203,0x409)]!=(ROOT/'assets/ExpertIDLE.ico').read_bytes():raise ValueError('Host icon mismatch')
    manifest=items[(24,1,0x409)]
    if b'level="asInvoker"' not in manifest or b'PerMonitorV2' not in manifest:raise ValueError('Bad privileges/DPI manifest')
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'embedded.eidupdate';p.write_bytes(embedded);release=inspect_archive(p)
        with zipfile.ZipFile(p) as z:
            if any(Path(n).suffix.lower() in ('.ttf','.otf','.woff','.woff2') for n in z.namelist()):raise ValueError('Font file in payload')
    icon_count=sum(key[0]==3 for key in items)
    if icon_count!=9:raise ValueError('Missing icon resolutions')
    return {'status':'PASS','path':str(executable),'bytes':executable.stat().st_size,'version':release['version'],
        'resource_icons':icon_count,'payload_files':len(release['files']),'payload_sha256':sha,
        'gui_subsystem':True,'privileges':'asInvoker','dpi_manifest':'PerMonitorV2','mode':mode,
        'runtime_bundle_bytes':len(runtime) if runtime else 0,
        'sha256':hashlib.sha256(executable.read_bytes()).hexdigest(),
        'native_windows_execution':'NOT_RUN','digital_signature':False}

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('exe',type=Path);ap.add_argument('--package',type=Path);ap.add_argument('--report',type=Path);a=ap.parse_args()
    data=inspect(a.exe,a.package);text=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    if a.report:
        a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(text,encoding='utf-8')
    print(text)
