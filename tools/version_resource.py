"""First-party VERSIONINFO for Windows Task Manager / file properties."""
from __future__ import annotations
import struct

def pad(value):return value+b'\0'*((-len(value))%4)
def utf16(value):return (value+'\0').encode('utf-16le')
def block(key,value=b'',kind=0,length=None,children=()):
    head=pad(struct.pack('<HHH',0,len(value)//2 if kind else len(value),kind)+utf16(key))
    if length is not None:head=struct.pack('<HHH',0,length,kind)+head[6:]
    result=pad(head+value)+b''.join(pad(child) for child in children)
    return struct.pack('<H',len(result))+result[2:]

def version_info(version,filename,description='ExpertIDLE'):
    core,_,suffix=version.partition('-');parts=[int(x) for x in core.split('.')]
    build=int(suffix.split('.')[-1]) if suffix.split('.')[-1].isdigit() else 0
    hi=(parts[0]<<16)|parts[1];lo=(parts[2]<<16)|build
    fixed=struct.pack('<13I',0xFEEF04BD,0x00010000,hi,lo,hi,lo,0x3f,0,0x40004,1,0,0,0)
    fields={'CompanyName':'ExpertX_DA','FileDescription':description,'FileVersion':version,
            'InternalName':filename.removesuffix('.exe'),'OriginalFilename':filename,
            'ProductName':'ExpertIDLE','ProductVersion':version,'LegalCopyright':'ExpertX_DA'}
    strings=block('StringFileInfo',kind=1,children=[block('040904B0',kind=1,
        children=[block(k,utf16(v),kind=1) for k,v in fields.items()])])
    translations=block('VarFileInfo',kind=1,children=[block('Translation',struct.pack('<HH',0x409,1200))])
    return block('VS_VERSION_INFO',fixed,children=[strings,translations])
