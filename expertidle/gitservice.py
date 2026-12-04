"""Local Git operations. No network, reset, checkout or clean commands are automatic."""
from __future__ import annotations
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
from functools import partial

_git_executable=None
_git_executable_lock=threading.Lock()
MAX_GIT_OUTPUT=2*1024*1024
_GIT_READ_CHUNK=64*1024


class GitOutputLimitError(OSError):pass


def _read_bounded(stream,chunks,overflow,errors,error_lock,alert):
    """Drain one process pipe without retaining more than MAX_GIT_OUTPUT."""
    total=0;read=getattr(stream,'read1',stream.read)
    try:
        while True:
            chunk=read(min(_GIT_READ_CHUNK,MAX_GIT_OUTPUT-total+1))
            if not chunk:return
            remaining=MAX_GIT_OUTPUT-total
            if len(chunk)>remaining:
                if remaining:chunks.append(chunk[:remaining])
                overflow.set();alert.set();return
            chunks.append(chunk);total+=len(chunk)
    except Exception as exc:
        with error_lock:errors.append(exc)
        alert.set()
    finally:
        try:stream.close()
        except (OSError,ValueError):pass

def git_executable():
    """Resolve Git once after first use; repeated PATH probes can hit slow drives."""
    global _git_executable
    if _git_executable:return _git_executable
    with _git_executable_lock:
        if not _git_executable:_git_executable=shutil.which('git')
    return _git_executable


def parse_status(raw: bytes):
    entries=raw.decode('utf-8','replace').split('\0');result=[];index=0
    while index<len(entries):
        entry=entries[index];index+=1
        if len(entry)<4:continue
        status,path=entry[:2],entry[3:]
        original=None
        if 'R' in status or 'C' in status:
            if index<len(entries):original=entries[index];index+=1
        result.append({'status':status,'path':path,'original':original,'staged':status[0] not in (' ','?'),'unstaged':status[1]!=' '})
    return result


class GitService:
    def __init__(self):
        self.events=queue.Queue();self.tasks=queue.Queue();self.closed=threading.Event();self.serial=0
        self.start_lock=threading.Lock()
        self.thread=threading.Thread(target=self._work,daemon=True,name='ExpertIDLE-Git')

    def submit(self,action,cwd,**kwargs):
        with self.start_lock:
            if self.closed.is_set():raise RuntimeError('Сервис Git закрыт.')
            self.serial+=1;self.tasks.put({'id':self.serial,'action':action,'cwd':str(cwd),**kwargs})
            if self.thread.ident is None:self.thread.start()
            return self.serial

    @staticmethod
    def command(cwd,*args,timeout=20,cancel=None):
        executable=git_executable()
        if not executable:raise FileNotFoundError('Git не найден. Установи Git for Windows и добавь его в PATH.')
        env=os.environ.copy();env.update(GIT_TERMINAL_PROMPT='0',GIT_PAGER='cat',GIT_OPTIONAL_LOCKS='0',LC_ALL='C')
        flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        argv=[executable,'--no-pager','-c','core.fsmonitor=false',*args]
        if cancel is not None and cancel.is_set():raise RuntimeError('Git отменён.')
        from .processes import kill_tree
        from .process_owner import spawn_owned
        process=spawn_owned(argv,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**flags)
        chunks=[[],[]];overflow=threading.Event();alert=threading.Event();errors=[];error_lock=threading.Lock()
        readers=[threading.Thread(target=_read_bounded,args=(stream,chunks[index],overflow,errors,error_lock,alert),daemon=True,name=f'ExpertIDLE-Git-{name}')
                 for index,(name,stream) in enumerate((('stdout',process.stdout),('stderr',process.stderr)))]
        for reader in readers:reader.start()
        deadline=time.monotonic()+timeout
        try:
            while process.poll() is None:
                if overflow.is_set():raise GitOutputLimitError('Вывод Git превышает ограничение 2 МиБ.')
                with error_lock:
                    if errors:raise errors[0]
                if cancel is not None and cancel.is_set():raise RuntimeError('Git отменён.')
                remaining=deadline-time.monotonic()
                if remaining<=0:raise subprocess.TimeoutExpired(argv,timeout)
                alert.wait(min(.05,remaining));alert.clear()
        finally:
            kill_tree(process)
            for reader in readers:reader.join()
        if overflow.is_set():raise GitOutputLimitError('Вывод Git превышает ограничение 2 МиБ.')
        with error_lock:
            if errors:raise errors[0]
        out,err=(b''.join(parts) for parts in chunks)
        if process.returncode:
            raise RuntimeError(err.decode('utf-8','replace')[:2000] or out.decode('utf-8','replace')[:2000] or f'Git exit {process.returncode}')
        return out

    @classmethod
    def execute(cls,task,*,cancel=None):
        command=partial(cls.command,cancel=cancel)
        cwd=task['cwd'];action=task['action']
        root=command(cwd,'rev-parse','--show-toplevel').decode('utf-8','replace').strip()
        if action=='history':
            from .history import history
            return history(command,root,task.get('offset',0))
        if action=='commit_detail':
            from .history import commit
            return commit(command,root,task.get('oid'))
        if action=='gutter':
            from .gutter_diff import line_markers
            path=Path(task['path']).resolve()
            relative=path.relative_to(Path(root).resolve()).as_posix()
            try:
                command(root,'rev-parse','--verify','HEAD')
                raw=command(root,'show','--no-ext-diff','--no-textconv','HEAD:'+relative)
                base=raw.decode(task.get('encoding','utf-8'))
            except RuntimeError:
                # A new file or repository without a first commit has an empty baseline.
                base=''
            source=task.get('source','')
            return {'root':root,'markers':line_markers(base,source)}
        if action=='status':
            try:branch=command(root,'symbolic-ref','--short','HEAD').decode().strip()
            except RuntimeError:branch=command(root,'rev-parse','--short','HEAD').decode().strip()+' (detached)'
            return {'root':root,'branch':branch,'items':parse_status(command(root,'status','--porcelain=v1','-z','--untracked-files=normal'))}
        path=task.get('path')
        if path:
            # Repository-relative path from status, never interpolated into a shell.
            candidate=Path(root)/path
            if not candidate.resolve().is_relative_to(Path(root).resolve()):raise ValueError('Путь выходит за пределы репозитория.')
        if action=='diff':
            flags=['--cached'] if task.get('staged') else []
            if task.get('untracked'):
                target=Path(root)/path
                if target.stat().st_size>1024*1024:return {'text':'Предпросмотр ограничен 1 МиБ.'}
                raw=target.read_bytes()
                if b'\0' in raw:return {'text':'Двоичный файл.'}
                return {'text':''.join('+'+line+'\n' for line in raw.decode('utf-8','replace').splitlines())}
            return {'text':command(root,'diff','--no-ext-diff','--no-textconv',*flags,'--',path).decode('utf-8','replace')}
        if action=='stage':command(root,'add','--',path)
        elif action=='unstage':
            try:command(root,'rev-parse','--verify','HEAD');exists=True
            except RuntimeError:exists=False
            if exists:command(root,'restore','--staged','--',path)
            else:command(root,'rm','--cached','--',path)
        elif action=='commit':
            if not task.get('message','').strip():raise ValueError('Сообщение коммита пустое.')
            return {'text':command(root,'commit','-m',task['message'],timeout=60).decode('utf-8','replace')}
        else:raise ValueError(f'Неизвестное действие: {action}')
        return {'text':'Готово'}

    def _work(self):
        while not self.closed.is_set():
            task=self.tasks.get()
            if self.closed.is_set():return
            try:result=self.execute(task,cancel=self.closed)
            except (OSError,RuntimeError,ValueError,UnicodeError,subprocess.TimeoutExpired) as exc:result={'error':str(exc)}
            if not self.closed.is_set():self.events.put({**task,**result})

    def drain(self):
        values=[]
        while True:
            try:values.append(self.events.get_nowait())
            except queue.Empty:return values

    def close(self):
        with self.start_lock:
            self.closed.set()
            self.tasks.put_nowait(None)
        if self.thread.ident is not None and threading.current_thread() is not self.thread:self.thread.join(timeout=5)
