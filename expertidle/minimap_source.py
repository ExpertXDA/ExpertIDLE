"""Owned temporary shared-memory input for the overview worker, never pickle."""
from __future__ import annotations
import hashlib
import os
import re
import sys
import uuid
from .minimap_index import LAYERS,MAX_EVENTS,RECORD

MAX_CHARACTERS=8*1024*1024
MAX_BYTES=MAX_CHARACTERS*4+MAX_EVENTS*RECORD.size
_NAME=re.compile(r'eid_minimap_[0-9a-f]{32}\Z')


class SourceBuffer:
    def __init__(self,source,events):
        from multiprocessing.shared_memory import SharedMemory
        self.memory=None;self.closed=False
        text=source[:MAX_CHARACTERS].encode('utf-8','surrogatepass');chunks=[];counts=[];total=0
        for kind in LAYERS:
            raw=bytearray()
            for line,weight in events.get(kind,()):
                if type(line) is not int or type(weight) is not int or not 1<=line<=0xffffffff or not 1<=weight<=0xffffffff:raise ValueError('Invalid overview event.')
                total+=1
                if total>MAX_EVENTS:raise ValueError('Too many overview events.')
                raw.extend(RECORD.pack(line,weight))
            chunks.append(raw);counts.append(len(raw)//RECORD.size)
        size=len(text)+sum(map(len,chunks));name='eid_minimap_'+uuid.uuid4().hex
        digest=hashlib.sha256(text)
        for chunk in chunks:digest.update(chunk)
        self.memory=SharedMemory(name=name,create=True,size=max(1,size))
        try:
            self.memory.buf[:len(text)]=text;offset=len(text)
            for chunk in chunks:self.memory.buf[offset:offset+len(chunk)]=chunk;offset+=len(chunk)
        except BaseException:self.close();raise
        self.description={'name':name,'bytes':size,'source_bytes':len(text),'counts':counts,'sha256':digest.hexdigest(),
                          'partial':len(source)>MAX_CHARACTERS}
    def close(self):
        if self.closed:return
        self.closed=True
        if self.memory is not None:
            try:self.memory.close()
            finally:
                try:self.memory.unlink()
                except FileNotFoundError:pass
    def __enter__(self):return self
    def __exit__(self,*_):self.close()


def read(description):
    from multiprocessing.shared_memory import SharedMemory
    if type(description) is not dict:raise ValueError('Invalid overview buffer metadata.')
    name=description.get('name');size=description.get('bytes');length=description.get('source_bytes');counts=description.get('counts');digest=description.get('sha256')
    if type(name) is not str or _NAME.fullmatch(name) is None:raise ValueError('Invalid overview buffer name.')
    if type(size) is not int or not 0<=size<=MAX_BYTES or type(length) is not int or not 0<=length<=min(size,MAX_CHARACTERS*4):raise ValueError('Invalid overview buffer length.')
    if type(counts) is not list or len(counts)!=len(LAYERS) or any(type(n) is not int or n<0 for n in counts) or sum(counts)>MAX_EVENTS:raise ValueError('Invalid overview event counts.')
    if length+sum(counts)*RECORD.size!=size or type(digest) is not str or re.fullmatch('[0-9a-f]{64}',digest) is None:raise ValueError('Invalid overview buffer metadata.')
    if type(description.get('partial')) is not bool:raise ValueError('Invalid overview partial flag.')
    if os.name=='nt' or sys.version_info>=(3,13):
        options={'track':False} if sys.version_info>=(3,13) else {}
        memory=SharedMemory(name=name,**options)
        try:
            if memory.size<max(1,size):raise ValueError('Overview buffer is too small.')
            raw=bytes(memory.buf[:size])
        finally:memory.close()
    elif sys.platform.startswith('linux'):
        # Python 3.11/3.12 have no track=False. A second resource tracker must
        # not unlink the parent's mapping when this independent worker exits.
        import mmap
        fd=os.open('/dev/shm/'+name,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            if os.fstat(fd).st_size<max(1,size):raise ValueError('Overview buffer is too small.')
            with mmap.mmap(fd,max(1,size),access=mmap.ACCESS_READ) as memory:raw=memory[:size]
        finally:os.close(fd)
    else:raise ValueError('Read-only overview buffers require Python 3.13 on this platform.')
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Overview buffer changed.')
    text=raw[:length].decode('utf-8','surrogatepass');events=[];offset=length
    for count in counts:
        end=offset+count*RECORD.size;events.append(raw[offset:end]);offset=end
    return text,events
