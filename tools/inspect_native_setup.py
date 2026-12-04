"""Parse emitted PE images. This is structural inspection, NOT Windows execution."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.inspect_installer import resources


def imported_dlls(path:Path):
    raw=path.read_bytes();pe=struct.unpack_from('<I',raw,0x3c)[0];opt=pe+24
    n=struct.unpack_from('<H',raw,pe+6)[0];size=struct.unpack_from('<H',raw,pe+20)[0]
    def offset(rva):
        for i in range(n):
            vs,start,rs,where=struct.unpack_from('<IIII',raw,opt+size+i*40+8)
            if start<=rva<start+rs:return where+rva-start
        raise ValueError('RVA out of bounds')
    address=struct.unpack_from('<I',raw,opt+112+8)[0]
    imports=[]
    if address:
        pos=offset(address)
        for _ in range(256):
            descriptor=struct.unpack_from('<IIIII',raw,pos);pos+=20
            if not any(descriptor):break
            start=offset(descriptor[3]);end=raw.index(b'\0',start,start+256)
            imports.append(raw[start:end].decode('ascii').lower())
        else:raise ValueError('Unterminated imports')
    clr=struct.unpack_from('<II',raw,opt+112+14*8)
    return sorted(imports),clr


def inspect(path:Path):
    items=resources(path);imports,clr=imported_dlls(path)
    if clr!=(0,0):raise ValueError('Unexpected CLR runtime requirement')
    allowed={'kernel32.dll','user32.dll','gdi32.dll','gdiplus.dll','shell32.dll','comdlg32.dll','bcrypt.dll','dwmapi.dll'}
    if not set(imports)<=allowed:raise ValueError('Unexpected host DLLs: '+repr(imports))
    ico=(ROOT/'assets/ExpertIDLE.ico').read_bytes();n=struct.unpack_from('<H',ico,4)[0]
    for i in range(n):
        size,offset=struct.unpack_from('<II',ico,6+16*i+8)
        if items[(3,i+1,0x409)]!=ico[offset:offset+size]:raise ValueError('Icon differs from approved export')
    info=items[(16,1,0x409)]
    if 'ExpertX_DA'.encode('utf-16le') not in info:raise ValueError('Author metadata missing')
    return {'status':'PASS','path':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'bytes':path.stat().st_size,'imports':imports,'clr_directory':list(clr),
            'approved_icon_frames':n,'windows_execution':'NOT_RUN','scope':'PE/resources/imports, not native runtime'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('exe',type=Path);p.add_argument('--report',type=Path);a=p.parse_args()
    result=inspect(a.exe);text=json.dumps(result,ensure_ascii=False,indent=2)+'\n'
    if a.report:
        a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(text,encoding='utf-8')
    print(text)
