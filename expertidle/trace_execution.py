"""Explicit trace worker operation. Runs user code; this is not static analysis."""
from __future__ import annotations

import hashlib
import base64
import io
import os
from pathlib import Path
import platform
import sys
import types
import tokenize

from .trace_recorder import Recorder,TraceLimits
from .trace_values import ValueLimits,snapshot,exception_snapshot


class _TraceStream:
    """Tee output to the real pipe and timestamp bounded trace fragments."""
    def __init__(self,stream,recorder,kind):self._stream=stream;self._recorder=recorder;self._kind=kind
    def write(self,text):
        result=self._stream.write(text)
        if text:self._recorder.output(self._kind,text,sys._getframe(1))
        return result
    def flush(self):return self._stream.flush()
    def __getattr__(self,name):return getattr(self._stream,name)


def _text(value,maximum):
    if type(value) is not str or len(value)>maximum or '\0' in value:
        raise ValueError('Invalid trace execution text')
    return value


def execute(payload,channel):
    allowed={'buffer','path','root','argv','stdin','limits'}
    if type(payload) is not dict or set(payload)-allowed:raise ValueError('Invalid trace execution request')
    root=Path(_text(payload.get('root'),4096)).resolve(strict=True)
    path=Path(_text(payload.get('path'),4096)).resolve()
    if not root.is_dir() or not path.is_absolute():raise ValueError('Invalid trace project root')
    relative=path.relative_to(root).as_posix()
    argv=payload.get('argv',[])
    if type(argv) is not list or len(argv)>64:raise ValueError('Invalid trace arguments')
    for arg in argv:_text(arg,4096)
    stdin=_text(payload.get('stdin',''),64*1024)
    options=payload.get('limits',{})
    if type(options) is not dict or set(options)-{'events','memory','seconds','frames','values'}:raise ValueError('Invalid trace limits')
    options=dict(options)
    if 'values' in options:
        values=options['values']
        if type(values) is not dict or set(values)-{'depth','items','string','variables','nodes','bytes'}:raise ValueError('Invalid value limits')
        options['values']=ValueLimits(**values)
    limits=TraceLimits(**options)
    if limits.values.bytes>64*1024:raise ValueError('Trace snapshots must fit a bounded IPC batch')
    from .minimap_source import read
    source,events=read(payload.get('buffer'))
    if payload['buffer']['partial'] or any(events):raise ValueError('Trace requires a complete source-only snapshot')
    source_bytes=source.encode('utf-8','surrogatepass')
    if len(source_bytes)>2*1024*1024:raise ValueError('Trace source exceeds 2 MiB')
    digest=hashlib.sha256(source_bytes).hexdigest()
    source_count=0
    def emit_source(filename,source_path):
        nonlocal source_count
        if source_path==relative or source_count>=127:return
        resolved=Path(filename).resolve()
        if resolved.suffix not in ('.py','.pyw') or resolved.stat().st_size>2*1024*1024:return
        with tokenize.open(resolved) as stream:imported=stream.read(2*1024*1024+1)
        raw=imported.encode('utf-8')
        if len(raw)>2*1024*1024:return
        digest=hashlib.sha256(raw).hexdigest();source_count+=1
        chunk=48*1024
        for offset in range(0,max(1,len(raw)),chunk):
            part=raw[offset:offset+chunk]
            channel.send('partial',{'source':{'path':source_path,'sha256':digest,'bytes':len(raw),
                'offset':offset,'final':offset+len(part)==len(raw),'data':base64.b64encode(part).decode('ascii')}})
    recorder=Recorder(root,limits=limits,retain=False,source=emit_source,
        emit=lambda batch:channel.send('partial',{'events':batch}))
    metadata={'source_hash':digest,'path':relative,'python':platform.python_version(),
              'platform':sys.platform,'interpreter':sys.executable,'program_status':'completed'}
    # Emit provenance before executing, including a syntax-error run.
    channel.send('partial',{'metadata':metadata})
    old_argv,old_path,old_stdin,old_stdout,old_stderr,old_main=sys.argv,sys.path,sys.stdin,sys.stdout,sys.stderr,sys.modules.get('__main__')
    previous_cwd=Path.cwd()
    module=types.ModuleType('__main__');module.__file__=str(path)
    module.__package__=None;module.__spec__=None
    try:
        sys.argv=[str(path),*argv];sys.path=[str(path.parent),*old_path]
        sys.stdin=io.StringIO(stdin);sys.modules['__main__']=module;os.chdir(root)
        try:
            code=compile(source,str(path),'exec')
            with recorder:
                sys.stdout=_TraceStream(old_stdout,recorder,'stdout');sys.stderr=_TraceStream(old_stderr,recorder,'stderr')
                exec(code,module.__dict__)
        except BaseException as exc:
            # Snapshot known metadata; never format a user exception/traceback.
            _,_,tb=sys.exc_info();frames=[]
            while tb is not None and len(frames)<32:
                try:filename=Path(tb.tb_frame.f_code.co_filename).resolve().relative_to(root).as_posix()
                except (ValueError,OSError,RuntimeError):filename=None
                if filename is not None:
                    frames.append({'path':filename,'line':tb.tb_lineno,'function':tb.tb_frame.f_code.co_name[:256]})
                tb=tb.tb_next
            if type(exc) is SystemExit:
                status=exc.code
                if status is None or type(status) is int and status==0:
                    metadata['program_status']='completed'
                else:metadata.update(program_status='exited',exit=snapshot(status,limits.values))
            else:
                metadata.update(program_status='error',exception={**exception_snapshot(exc,limits.values),'frames':frames})
                if type(exc) is SyntaxError:
                    metadata['exception']['syntax_line']=exc.lineno
    finally:
        sys.argv,sys.path,sys.stdin,sys.stdout,sys.stderr=old_argv,old_path,old_stdin,old_stdout,old_stderr
        if old_main is None:sys.modules.pop('__main__',None)
        else:sys.modules['__main__']=old_main
        os.chdir(previous_cwd)
    return {**metadata,**recorder.summary()}
