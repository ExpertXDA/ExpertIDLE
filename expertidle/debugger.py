"""Debug Adapter Protocol client backed by debugpy, using stdio, not public ports."""
from __future__ import annotations
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
from .runtime import console_python
import threading
import time
from .processes import ProcessSession, kill_tree
from .process_owner import spawn_owned

class DAPClient:
    def __init__(self):
        self.process=None;self.events=queue.Queue();self.seq=0;self.lock=threading.Lock();self.seq_lock=threading.Lock()
        self.terminal=None;self.closed=False;self.capabilities={}

    def start(self):
        if self.process and self.process.poll() is None:raise RuntimeError('Отладчик уже работает.')
        flags={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        env=os.environ.copy();env['PYTHONIOENCODING']='utf-8';env['PYDEVD_DISABLE_FILE_VALIDATION']='1'
        self.process=spawn_owned([console_python(),'-X','frozen_modules=off','-m','debugpy.adapter'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,**flags)
        threading.Thread(target=self._read,daemon=True,name='ExpertIDLE-DAP').start()
        threading.Thread(target=self._errors,daemon=True).start()
        return self.request('initialize',{'clientID':'ExpertIDLE','clientName':'ExpertIDLE','adapterID':'python','pathFormat':'path','linesStartAt1':True,'columnsStartAt1':True,'supportsVariableType':True,'supportsVariablePaging':True,'supportsRunInTerminalRequest':True,'supportsProgressReporting':True,'locale':'ru-RU'})

    def send(self,message):
        raw=json.dumps(message,ensure_ascii=False).encode('utf-8')
        with self.lock:
            if self.closed or not self.process or not self.process.stdin:raise RuntimeError('DAP не подключён.')
            self.process.stdin.write(f'Content-Length: {len(raw)}\r\n\r\n'.encode('ascii')+raw);self.process.stdin.flush()

    def request(self,command,arguments=None):
        with self.seq_lock:
            self.seq+=1;seq=self.seq
        self.send({'seq':seq,'type':'request','command':command,'arguments':arguments or {}})
        return seq

    def response(self,request,body=None,error=None):
        with self.seq_lock:
            self.seq+=1;seq=self.seq
        message={'seq':seq,'type':'response','request_seq':request['seq'],'command':request['command'],'success':error is None,'body':body or {}}
        if error:message['message']=error
        self.send(message)

    def launch(self,path,interpreter,cwd=None,args=None,stop_on_entry=False):
        return self.request('launch',{'name':Path(path).name,'type':'python','request':'launch','program':str(path),'python':[str(interpreter)],'cwd':str(cwd or Path(path).parent),'args':args or [],'console':'integratedTerminal','redirectOutput':False,'stopOnEntry':stop_on_entry,'justMyCode':True,'subProcess':False})

    def _read(self):
        stream=self.process.stdout
        try:
            while not self.closed:
                length=None
                while True:
                    line=stream.readline(8192)
                    if not line:return
                    if line in (b'\r\n',b'\n'):break
                    if line.lower().startswith(b'content-length:'):length=int(line.split(b':',1)[1].strip())
                if length is None or length<0 or length>32*1024*1024:raise ValueError('Некорректная длина DAP-сообщения.')
                raw=bytearray()
                while len(raw)<length:
                    part=stream.read(length-len(raw))
                    if not part:return
                    raw.extend(part)
                message=json.loads(raw)
                if message.get('type')=='request' and message.get('command')=='runInTerminal':
                    try:
                        args=message['arguments'];self.terminal=ProcessSession()
                        pid=self.terminal.start(args['args'],args.get('cwd'),args.get('env'))
                        self.response(message,{'processId':pid,'shellProcessId':pid})
                    except BaseException as exc:self.response(message,error=str(exc))
                else:self.events.put(message)
        except (OSError,ValueError,TypeError) as exc:
            if not self.closed:self.events.put({'type':'transport_error','message':str(exc)})
        finally:
            self.events.put({'type':'transport_closed'})
            try:stream.close()
            except OSError:pass

    def _errors(self):
        try:
            for raw in self.process.stderr:
                if self.closed:break
                self.events.put({'type':'adapter_log','text':raw.decode('utf-8','replace')})
        except (OSError,ValueError):pass
        finally:
            try:self.process.stderr.close()
            except OSError:pass

    def drain(self):
        result=[]
        for _ in range(200):
            try:result.append(self.events.get_nowait())
            except queue.Empty:break
        return result

    def close(self):
        if self.closed:return
        if self.process and self.process.poll() is None:
            try:self.request('disconnect',{'terminateDebuggee':True})
            except (OSError,RuntimeError):pass
        self.closed=True
        if self.terminal:self.terminal.close()
        kill_tree(self.process)
        if self.process and self.process.stdin:
            try:self.process.stdin.close()
            except OSError:pass
