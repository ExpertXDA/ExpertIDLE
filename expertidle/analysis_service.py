"""Background analysis with latest-request coalescing and hard subprocess timeouts."""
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
from .process_owner import spawn_owned,finish_owned

class AnalysisService:
    def __init__(self):
        self.requests=queue.Queue(maxsize=32);self.results=queue.Queue(maxsize=64)
        self.closed=threading.Event();self.serial=0;self.process=None
        self.process_lock=threading.Lock()
        self.start_lock=threading.Lock()
        self.thread=threading.Thread(target=self._work,daemon=True,name='ExpertIDLE-analysis')

    def request(self,action,source,**kwargs):
        with self.start_lock:
            if self.closed.is_set():raise RuntimeError('Сервис анализа закрыт.')
            self.serial+=1
            value={'id':self.serial,'action':action,'source':source,**kwargs}
            try:self.requests.put_nowait(value)
            except queue.Full:
                try:self.requests.get_nowait()
                except queue.Empty:pass
                self.requests.put_nowait(value)
            if self.thread.ident is None:self.thread.start()
            return self.serial

    def _work(self):
        while not self.closed.is_set():
            request=self.requests.get()
            if request is None:return
            # Drop old diagnostics for the same buffer, without dropping explicit commands.
            backlog=[request]
            while True:
                try:backlog.append(self.requests.get_nowait())
                except queue.Empty:break
            for index,request in enumerate(backlog):
                if self.closed.is_set():break
                if request['action']=='diagnose' and any(r['action']=='diagnose' and r.get('editor')==request.get('editor') for r in backlog[index+1:]):continue
                process=None
                try:
                    flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
                    env=os.environ.copy();env['PYTHONIOENCODING']='utf-8';env['PYTHONUTF8']='1'
                    with self.process_lock:
                        if self.closed.is_set():return
                        process=spawn_owned([console_python(),'-u',str(Path(__file__).with_name('analysis_worker.py'))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**flags,env=env)
                        self.process=process
                    try:out,err=process.communicate((json.dumps(request,ensure_ascii=False)+'\n').encode('utf-8'),timeout=10)
                    except subprocess.TimeoutExpired:
                        from .processes import kill_tree
                        kill_tree(process);out,err=process.communicate()
                        raise TimeoutError('Анализ превысил 10 секунд; рабочий процесс остановлен.')
                    response=json.loads(out.decode('utf-8').splitlines()[-1]) if out else {'error':err.decode('utf-8','replace')[:1000],'items':[]}
                    response.update(editor=request.get('editor'),revision=request.get('revision'),action=request['action'],id=request['id'],cursor=request.get('cursor'))
                except (OSError,ValueError,TimeoutError,IndexError) as exc:
                    response={'id':request['id'],'editor':request.get('editor'),'action':request['action'],'revision':request.get('revision'),'error':str(exc),'items':[]}
                finally:
                    finish_owned(process)
                    with self.process_lock:self.process=None
                if not self.closed.is_set():
                    try:self.results.put_nowait(response)
                    except queue.Full:pass

    def drain(self):
        items=[]
        while True:
            try:items.append(self.results.get_nowait())
            except queue.Empty:return items

    def close(self):
        with self.start_lock:
            self.closed.set()
            try:self.requests.put_nowait(None)
            except queue.Full:pass
        with self.process_lock:process=self.process
        if process and process.poll() is None:
            from .processes import kill_tree
            try:kill_tree(process)
            except OSError:pass
        if self.thread.ident is not None and threading.current_thread() is not self.thread:self.thread.join(timeout=5)
