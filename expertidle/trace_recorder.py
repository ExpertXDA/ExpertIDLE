"""Explicit, main-thread CPython recorder; detached JSON events, bounded storage.

This executes no code on import. Callers own the separate process, wall timeout,
stdout/stdin and cancellation. Reaching an in-process limit stops RECORDING and
marks a partial trace; the explicitly executed program continues. Not a sandbox.
"""
from __future__ import annotations

from dataclasses import dataclass,field
import dis
import itertools
import json
from pathlib import Path
import sys
import threading
import time

from .trace_values import ValueLimits,snapshot,snapshot_locals,exception_snapshot


@dataclass(frozen=True)
class TraceLimits:
    events: int = 25000
    memory: int = 64*1024*1024
    seconds: float = 60.
    frames: int = 256
    values: ValueLimits = field(default_factory=ValueLimits)

    def __post_init__(self):
        for name,low,high in (('events',1,1000000),('memory',1024*1024,128*1024*1024),('frames',1,512)):
            value=getattr(self,name)
            if type(value) is not int or not low<=value<=high:raise ValueError('Invalid trace limit: '+name)
        if type(self.seconds) not in (int,float) or not .01<=self.seconds<=3600:
            raise ValueError('Invalid trace time limit')
        if type(self.values) is not ValueLimits:raise ValueError('Invalid trace value limits')


class Recorder:
    def __init__(self,root,*,limits=None,emit=None,source=None,retain=True):
        self.root=Path(root).resolve();self.limits=limits or TraceLimits()
        if type(self.limits) is not TraceLimits:raise ValueError('Invalid trace limits')
        self.emit=emit;self.source=source;self.retain=retain;self.events=[];self.frames={};self.paths={}
        self.count=0;self.serial=0;self.memory=0;self.partial=False;self.reason=None
        self.started=None;self.thread_id=None;self._entered=False;self._finished=False
        self._batch=[];self._batch_bytes=0;self._last_time=0;self._callback=None;self._exception_frames=set()

    def __enter__(self):
        if self._entered or self._finished:raise RuntimeError('Recorder cannot be reused')
        if sys.gettrace() is not None:raise RuntimeError('Trace conflicts with the active debugger/trace hook')
        self.thread_id=threading.get_ident();self.started=time.monotonic_ns();self._entered=True
        self._callback=self._trace;sys.settrace(self._callback);return self

    def __exit__(self,*exc):
        if not self.partial and sys.gettrace() is not self._callback:self.stop('hook_replaced')
        sys.settrace(None);self._entered=False;self._finished=True
        try:self.flush()
        finally:self.frames.clear();self.paths.clear();self._exception_frames.clear()

    def stop(self,reason):
        if not self.partial:self.partial=True;self.reason=reason
        # Local frame callbacks may remain registered until the next return.
        # The partial guard prevents any further snapshots immediately.
        sys.settrace(None);self.frames.clear();self._exception_frames.clear()

    def flush(self):
        if self._batch and self.emit is not None:
            batch=self._batch;self._batch=[];self._batch_bytes=0
            self.emit(batch)

    def summary(self):
        return {'event_count':self.count,'partial_trace':self.partial,'reason':self.reason,
                'retained_bytes':self.memory if self.retain else 0,
                'recorded_bytes':self.memory,'scope':'main_thread','thread_id':self.thread_id,
                'limit_action':'stop_recording_continue_program'}

    def decoded(self):
        return (json.loads(event) for event in self.events)

    def path(self,filename):
        if filename in self.paths:return self.paths[filename]
        if len(self.paths)>=512:self.stop('paths');return None
        relative=None
        if not filename.startswith('<'):
            try:relative=Path(filename).resolve().relative_to(self.root).as_posix()
            except (ValueError,OSError,RuntimeError):pass
        self.paths[filename]=relative
        if relative is not None and self.source is not None:
            try:self.source(filename,relative)
            except (OSError,ValueError,UnicodeError,RuntimeError):pass
        return relative

    def locals(self,frame):
        namespace=frame.f_locals
        if type(namespace) is dict:return snapshot_locals(namespace,self.limits.values)
        # CPython 3.13 optimized frames expose a builtin FrameLocalsProxy.
        # .items()/dict(proxy) eagerly materialize ALL locals. Read bounded
        # compiled names instead; this object comes directly from a real frame,
        # never from application input or a user mapping protocol.
        names=itertools.chain(frame.f_code.co_varnames,frame.f_code.co_cellvars,frame.f_code.co_freevars)
        selected={};scanned=0;limited=False
        for name in names:
            scanned+=1
            if scanned>self.limits.values.variables*4+64:limited=True;break
            if name in selected or name.startswith('__'):continue
            try:selected[name]=namespace[name]
            except KeyError:continue
            if len(selected)>self.limits.values.variables:limited=True;break
        result=snapshot_locals(selected,self.limits.values)
        result['scope']='compiled_locals'
        if limited:result.update(truncated=True,reason='variables')
        return result

    def _commit(self,record):
        encoded=json.dumps(record,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')
        cost=sys.getsizeof(encoded)+16
        if self.memory+cost>self.limits.memory-256*1024:self.stop('memory');return False
        self.memory+=cost;self._last_time=record['time_ns'];self.count+=1
        if self.retain:self.events.append(encoded)
        if self.emit is not None:
            self._batch.append(encoded.decode('ascii'));self._batch_bytes+=len(encoded)
            if len(self._batch)>=32 or self._batch_bytes>=128*1024:self.flush()
        return True

    def output(self,stream,text,frame):
        """Record bounded output fragments beside line events without owning stdout."""
        if self.partial or not self._entered or stream not in ('stdout','stderr') or type(text) is not str:return
        while frame is not None and id(frame) not in self.frames:frame=frame.f_back
        if frame is None:return
        for offset in range(0,len(text),4096):
            if self.partial:return
            now=time.monotonic_ns()-self.started
            if now>=int(self.limits.seconds*1000000000):self.stop('time');return
            if self.count>=self.limits.events:self.stop('events');return
            entry=self.frames.get(id(frame))
            if entry is None:return
            record={'index':self.count,'time_ns':max(now,self._last_time),'thread_id':self.thread_id,
                    'frame_id':entry[0],'parent':entry[1],'depth':entry[2],
                    'path':self.path(frame.f_code.co_filename),'line':frame.f_lineno,'function':frame.f_code.co_name[:256],
                    'event':stream,'locals':self.locals(frame),'output':text[offset:offset+4096]}
            if record['path'] is None:return
            self._commit(record)

    def _trace(self,frame,event,arg):
        if self.partial:return None
        if threading.get_ident()!=self.thread_id:return None
        if event not in ('call','line','return','exception'):return self._trace
        path=self.path(frame.f_code.co_filename)
        if path is None or self.partial:return None
        now=time.monotonic_ns()-self.started
        if now>=int(self.limits.seconds*1000000000):self.stop('time');return None
        if self.count>=self.limits.events:self.stop('events');return None
        key=id(frame)
        if event=='call':
            if len(self.frames)>=self.limits.frames:self.stop('frames');return None
            parent=None;depth=0;ancestor=frame.f_back
            while ancestor is not None:
                parent_entry=self.frames.get(id(ancestor))
                if parent_entry is not None:parent=parent_entry[0];depth=parent_entry[2]+1;break
                ancestor=ancestor.f_back
            self.serial+=1;self.frames[key]=(self.serial,parent,depth)
        entry=self.frames.get(key)
        if entry is None:return self._trace
        if event=='line':self._exception_frames.discard(key)
        elif event=='exception':self._exception_frames.add(key)
        record={'index':self.count,'time_ns':max(now,self._last_time),'thread_id':self.thread_id,
                'frame_id':entry[0],'parent':entry[1],'depth':entry[2],
                'path':path,'line':frame.f_lineno,'function':frame.f_code.co_name[:256],
                'event':event,'locals':self.locals(frame)}
        if event=='return':
            record['return']=snapshot(arg,self.limits.values)
            code=frame.f_code.co_code;offset=frame.f_lasti
            opname=dis.opname[code[offset]] if 0<=offset<len(code) else ''
            previous=dis.opname[code[offset-2]] if 2<=offset<len(code) else ''
            # 3.11 reports the YIELD offset; 3.13 reports the following RESUME.
            yielding=opname in ('YIELD_VALUE','YIELD_FROM') or (opname=='RESUME' and previous=='YIELD_VALUE')
            record['suspended']=yielding and key not in self._exception_frames
            self.frames.pop(key,None)
            self._exception_frames.discard(key)
        elif event=='exception':
            # arg is CPython's exact (type, value, traceback), not str(exception).
            record['exception']=exception_snapshot(arg[1],self.limits.values)
        # Opaque JSON strings keep worker_protocol node/depth limits independent
        # of the number of nested value snapshots in a batch.
        if not self._commit(record):return None
        return self._trace
