"""Supervised PTY/pipe processes shared by the terminal and DAP runInTerminal."""
from __future__ import annotations
import codecs
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time
from .process_owner import spawn_owned


def kill_tree(process):
    if not process:return
    if getattr(process,'_expert_owner',None) is not None:
        from .process_owner import finish_owned
        finish_owned(process);return
    if process.poll() is not None:return
    if os.name=='nt':
        try:subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,timeout=4,creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError,subprocess.TimeoutExpired):
            try:process.kill()
            except OSError:pass
    else:
        # Interactive shells may give their children separate process groups.
        descendants=[]
        if Path('/proc').is_dir():
            parents={}
            for entry in Path('/proc').iterdir():
                if entry.name.isdigit():
                    try:
                        stat=(entry/'stat').read_text().rsplit(')',1)[1].split()
                        parents.setdefault(int(stat[1]),[]).append(int(entry.name))
                    except (OSError,ValueError,IndexError):pass
            def collect(pid):
                for child in parents.get(pid,[]):collect(child);descendants.append(child)
            collect(process.pid)
        for pid in descendants:
            try:os.kill(pid,signal.SIGKILL)
            except (ProcessLookupError,PermissionError):pass
        try:os.killpg(process.pid,signal.SIGKILL)
        except (ProcessLookupError,PermissionError):
            try:process.kill()
            except OSError:pass
    try:process.wait(timeout=2)
    except subprocess.TimeoutExpired:pass


class ProcessSession:
    def __init__(self):
        self.process=None;self.pty=None;self.master=None
        self.events=queue.Queue(maxsize=256);self.closed=threading.Event()
        self.backend='offline';self.pid=None;self.started=False
        self.rows,self.cols=30,100

    def _emit(self,event):
        while not self.closed.is_set():
            try:self.events.put(event,timeout=.1);return
            except queue.Full:pass

    def start(self,argv,cwd=None,env=None,tty=True):
        if self.started:raise RuntimeError('Для нового процесса нужен новый ProcessSession.')
        self.started=True
        environment=os.environ.copy()
        environment.update(TERM='xterm-256color',COLORTERM='truecolor',PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
        if env:
            for key,value in env.items():
                if value is None:environment.pop(key,None)
                else:environment[key]=str(value)
        cwd=str(cwd or Path.home())
        if os.name=='nt' and tty:
            try:
                from winpty import PtyProcess
                # pywinpty already performs Windows argv quoting. Passing a
                # command string makes its shlex parser retain quoted paths,
                # then list2cmdline escapes those quotes a second time.
                self.pty=PtyProcess.spawn(list(argv),cwd=cwd,env=environment,dimensions=(self.rows,self.cols))
                self.pid=self.pty.pid;self.backend='ConPTY'
                threading.Thread(target=self._read_winpty,daemon=True).start()
                return self.pid
            except ImportError:pass
        if os.name!='nt' and tty:
            import pty
            master,slave=pty.openpty();self.master=master
            try:
                self.process=spawn_owned([sys.executable,str(Path(__file__).with_name('pty_launcher.py')),*list(argv)],cwd=cwd,env=environment,stdin=slave,stdout=slave,stderr=slave,start_new_session=True,close_fds=True)
            except BaseException:
                os.close(master);self.master=None;raise
            finally:os.close(slave)
            self.backend='PTY';self.resize(self.cols,self.rows)
            threading.Thread(target=self._read_fd,daemon=True).start()
        else:
            flags={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
            self.process=spawn_owned(list(argv),cwd=cwd,env=environment,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,**flags)
            self.backend='pipes'
            threading.Thread(target=self._read_pipe,daemon=True).start()
        self.pid=getattr(self.process,'_expert_target_pid',self.process.pid)
        threading.Thread(target=self._wait,daemon=True).start()
        return self.pid

    def shell(self,cwd):
        if os.name=='nt':argv=[os.environ.get('COMSPEC','cmd.exe'),'/Q']
        else:
            shell='/bin/bash' if Path('/bin/bash').exists() else '/bin/sh'
            argv=[shell,'--noprofile','--norc','-i'] if shell.endswith('bash') else [shell,'-i']
        return self.start(argv,cwd)

    def _read_fd(self):
        decoder=codecs.getincrementaldecoder('utf-8')('replace')
        try:
            while not self.closed.is_set():
                data=os.read(self.master,8192)
                if not data:break
                text=decoder.decode(data)
                if text:self._emit({'type':'output','text':text})
        except OSError:pass
        tail=decoder.decode(b'',final=True)
        if tail:self._emit({'type':'output','text':tail})

    def _read_pipe(self):
        decoder=codecs.getincrementaldecoder('utf-8')('replace')
        try:
            while not self.closed.is_set():
                data=self.process.stdout.read1(8192)
                if not data:break
                self._emit({'type':'output','text':decoder.decode(data)})
        except (OSError,ValueError):pass
        finally:
            tail=decoder.decode(b'',final=True)
            if tail:self._emit({'type':'output','text':tail})
            try:self.process.stdout.close()
            except (OSError,AttributeError):pass

    def _read_winpty(self):
        pty=self.pty
        try:
            while not self.closed.is_set() and pty.isalive():
                text=pty.read(8192)
                if text:self._emit({'type':'output','text':text})
        except (OSError,EOFError):pass
        if not self.closed.is_set():self._emit({'type':'exit','code':getattr(pty,'exitstatus',None)})

    def _wait(self):
        code=self.process.wait();time.sleep(.04)
        self._emit({'type':'exit','code':code})

    def write(self,text):
        if self.closed.is_set():raise RuntimeError('Терминал закрыт.')
        if self.pty:self.pty.write(text)
        elif self.master is not None:os.write(self.master,text.encode('utf-8'))
        elif self.process and self.process.stdin:
            self.process.stdin.write(text.encode('utf-8'));self.process.stdin.flush()
        else:raise RuntimeError('Терминал ещё не запущен.')

    def interrupt(self):
        if self.pty:
            self.pty.write('\x03');return
        if os.name!='nt' and self.master is not None:
            try:
                pid=os.tcgetpgrp(self.master)
                os.killpg(pid if pid>0 else self.pid,signal.SIGINT);return
            except (OSError,ProcessLookupError):pass
        if self.process:
            try:self.process.send_signal(signal.CTRL_BREAK_EVENT if os.name=='nt' else signal.SIGINT)
            except OSError:pass

    def resize(self,cols,rows):
        self.cols,self.rows=max(20,int(cols)),max(5,int(rows))
        if self.pty:
            try:self.pty.setwinsize(self.rows,self.cols)
            except OSError:pass
        elif self.master is not None:
            import fcntl,struct,termios
            try:fcntl.ioctl(self.master,termios.TIOCSWINSZ,struct.pack('HHHH',self.rows,self.cols,0,0))
            except OSError:pass

    def drain(self,limit=80):
        result=[]
        for _ in range(limit):
            try:result.append(self.events.get_nowait())
            except queue.Empty:break
        return result

    def close(self):
        self.closed.set()
        if self.pty:
            pty=self.pty
            try:pty.terminate(force=True)
            except (OSError,AttributeError):pass
            finally:
                try:pty.close(force=True)
                except (OSError,AttributeError):pass
                # pywinpty 3.x isalive() sets closed=True on natural exit;
                # close() then skips its owned socket cleanup. Release those
                # transports explicitly, including when terminate() failed.
                for name in ('fileobj','_server'):
                    transport=getattr(pty,name,None)
                    if transport is not None:
                        try:transport.close()
                        except OSError:pass
                self.pty=None
        kill_tree(self.process)
        if self.master is not None:
            try:os.close(self.master)
            except OSError:pass
            self.master=None
        if self.process and self.process.stdin:
            try:self.process.stdin.close()
            except OSError:pass
