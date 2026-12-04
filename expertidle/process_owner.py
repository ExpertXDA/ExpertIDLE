"""Ownership of a single worker process tree; no process-name based killing."""
from __future__ import annotations

import ctypes
import errno
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import threading
import time


class ProcessOwner:
    """Windows Job Object, Linux subreaper, or fallback POSIX process group.

    Construct immediately after spawn, before sending a worker its request.
    Windows and Linux owners remove descendants left after the root has exited.
    Other POSIX systems provide best-effort process-group cleanup only.
    This is lifecycle supervision, not a security sandbox.
    """
    def __init__(self, process, *, suspended=False):
        self.process = process
        self.job = None
        self.closed = False
        self._lock = threading.RLock()
        if os.name == 'nt':
            try:
                self._attach_job()
                if suspended:self._resume_primary()
            except BaseException:
                process.kill();process.wait(timeout=5)
                if self.job is not None:self.api.CloseHandle(self.job);self.job = None
                raise

    def _attach_job(self):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [('process_time', ctypes.c_longlong), ('job_time', ctypes.c_longlong),
                        ('flags', wintypes.DWORD), ('minimum_ws', ctypes.c_size_t),
                        ('maximum_ws', ctypes.c_size_t), ('active_processes', wintypes.DWORD),
                        ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD),
                        ('scheduling', wintypes.DWORD)]

        class IOCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in
                        ('read_ops', 'write_ops', 'other_ops', 'read_bytes', 'write_bytes', 'other_bytes')]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [('basic', BasicLimits), ('io', IOCounters),
                        ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                        ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t)]

        class Accounting(ctypes.Structure):
            _fields_ = [(name, ctypes.c_longlong) for name in
                        ('user_time','kernel_time','period_user_time','period_kernel_time')]+[
                        (name,wintypes.DWORD) for name in
                        ('faults','total_processes','active_processes','terminated_processes')]

        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        api.CreateJobObjectW.restype = wintypes.HANDLE
        api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        api.SetInformationJobObject.restype = wintypes.BOOL
        api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        api.AssignProcessToJobObject.restype = wintypes.BOOL
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        api.CloseHandle.restype = wintypes.BOOL
        api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        api.TerminateJobObject.restype = wintypes.BOOL
        api.QueryInformationJobObject.argtypes = [wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD,ctypes.c_void_p]
        api.QueryInformationJobObject.restype = wintypes.BOOL
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE,wintypes.DWORD]
        api.WaitForSingleObject.restype = wintypes.DWORD
        self._accounting_type = Accounting
        self.api = api
        job = api.CreateJobObjectW(None, None)
        if not job:raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not api.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            handle = api.OpenProcess(0x100 | 0x1, False, self.process.pid)  # SET_QUOTA | TERMINATE
            if not handle:raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not api.AssignProcessToJobObject(job, handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:api.CloseHandle(handle)
            self.job = job
        except BaseException:
            api.CloseHandle(job)
            raise

    def _resume_primary(self):
        # subprocess closes CreateProcess's thread handle. Recover only the
        # suspended process's primary thread through documented Toolhelp APIs.
        import ctypes
        from ctypes import wintypes
        class ThreadEntry(ctypes.Structure):
            _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD),
                        ('thread_id', wintypes.DWORD), ('owner_pid', wintypes.DWORD),
                        ('priority', wintypes.LONG), ('delta', wintypes.LONG), ('flags', wintypes.DWORD)]
        api = self.api
        # These two calls only advance a memory snapshot. WinDLL would release
        # and reacquire the GIL once per *system* thread; during QTest.qWait or
        # a busy GUI that turns a short enumeration into seconds of contention.
        # Keep the GIL for this tiny traversal, not for process creation/waits.
        walk = ctypes.PyDLL('kernel32', use_last_error=True)
        api.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        walk.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        walk.Thread32First.restype = wintypes.BOOL
        walk.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        walk.Thread32Next.restype = wintypes.BOOL
        api.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenThread.restype = wintypes.HANDLE
        api.ResumeThread.argtypes = [wintypes.HANDLE]
        api.ResumeThread.restype = wintypes.DWORD
        snapshot = api.CreateToolhelp32Snapshot(4, 0)  # TH32CS_SNAPTHREAD
        if snapshot == ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = ThreadEntry();entry.size = ctypes.sizeof(entry)
            exists = walk.Thread32First(snapshot, ctypes.byref(entry))
            while exists:
                if entry.owner_pid == self.process.pid:
                    thread = api.OpenThread(2, False, entry.thread_id)  # THREAD_SUSPEND_RESUME
                    if not thread:raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        previous = api.ResumeThread(thread)
                        if previous != 1:raise OSError('Worker primary thread did not resume from its initial suspension.')
                    finally:api.CloseHandle(thread)
                    return
                entry.size = ctypes.sizeof(entry)
                exists = walk.Thread32Next(snapshot, ctypes.byref(entry))
            raise OSError('Suspended worker primary thread not found.')
        finally:api.CloseHandle(snapshot)

    def _job_process_handles(self):
        """Pin current job processes so PID reuse cannot fake an exit barrier."""
        import ctypes
        from ctypes import wintypes
        maximum=4096;size=ctypes.sizeof(wintypes.DWORD)*2+ctypes.sizeof(ctypes.c_size_t)*maximum
        buffer=ctypes.create_string_buffer(size)
        if not self.api.QueryInformationJobObject(self.job,3,buffer,size,None):
            return []
        assigned=int.from_bytes(buffer.raw[:4],'little');count=int.from_bytes(buffer.raw[4:8],'little')
        if count>assigned or count>maximum:return []
        handles=[];offset=8;width=ctypes.sizeof(ctypes.c_size_t)
        for index in range(count):
            pid=int.from_bytes(buffer.raw[offset+index*width:offset+(index+1)*width],'little')
            handle=self.api.OpenProcess(0x100000,False,pid)  # SYNCHRONIZE
            if handle:handles.append(handle)
        return handles

    def terminate(self):
        with self._lock:
            if self.closed:return
            handles=self._job_process_handles() if self.job is not None else []
            if self.job is not None:
                import ctypes
                try:
                    if not self.api.TerminateJobObject(self.job, 1223):raise ctypes.WinError(ctypes.get_last_error())
                except BaseException:
                    for handle in handles:self.api.CloseHandle(handle)
                    raise
            elif getattr(self.process, '_expert_control_fd', None) is not None:
                self.process._expert_stop()
            else:
                # The group remains ours even if its root has already exited.
                try:os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:pass
            if self.process.poll() is None:
                try:self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    if getattr(self.process, '_expert_control_fd', None) is not None:
                        raise TimeoutError('Owned Linux process tree did not finish terminating.')
                    self.process.kill();self.process.wait(timeout=3)
            if self.job is not None:
                # Root exit is not a barrier for descendants. TerminateJobObject
                # requests their termination; publish completion only after the
                # owned job's documented active-process count has drained.
                deadline=time.monotonic()+3
                try:
                    for handle in handles:
                        remaining=max(0,int((deadline-time.monotonic())*1000))
                        if self.api.WaitForSingleObject(handle,remaining)==258:raise TimeoutError('Owned worker child did not finish terminating.')
                    while True:
                        accounting=self._accounting_type()
                        if not self.api.QueryInformationJobObject(self.job,1,ctypes.byref(accounting),ctypes.sizeof(accounting),None):
                            raise ctypes.WinError(ctypes.get_last_error())
                        if accounting.active_processes==0:break
                        if time.monotonic()>=deadline:raise TimeoutError('Owned worker process tree did not finish terminating.')
                        time.sleep(.005)
                finally:
                    for handle in handles:self.api.CloseHandle(handle)

    def close(self):
        with self._lock:
            if self.closed:return
            try:self.terminate()
            finally:
                self.closed = True
                if self.job is not None:
                    self.api.CloseHandle(self.job)
                    self.job = None
                close_control=getattr(self.process, '_expert_close_control', None)
                if close_control is not None:close_control()


class _LinuxOwnedPopen(subprocess.Popen):
    """Popen-compatible handle for a target behind a Linux subreaper."""
    def __init__(self, argv, **kwargs):
        if kwargs.get('shell'):
            raise ValueError('Owned Linux processes require an argv sequence, not shell=True.')
        if kwargs.get('executable') is not None:
            raise ValueError('Owned Linux processes do not support a separate executable argument.')
        target=[os.fsdecode(value) for value in argv]
        if not target:raise ValueError('Owned Linux processes require a non-empty argv sequence.')
        target_session=bool(kwargs.pop('start_new_session', False))
        target_environment=kwargs.pop('env',None)
        serialized_environment=json.dumps(None if target_environment is None else [
            [os.fsdecode(key),os.fsdecode(value)] for key,value in target_environment.items()
        ],ensure_ascii=True,separators=(',',':')).encode('ascii')
        pass_fds=tuple(kwargs.pop('pass_fds', ()))
        close_fds=kwargs.get('close_fds', True)
        control_read,control_write=os.pipe()
        status_read,status_write=os.pipe()
        environment_read,environment_write=os.pipe()
        for fd in (control_read,status_write,environment_read):os.set_inheritable(fd,True)
        launcher=[sys.executable,'-I',str(Path(__file__).resolve()),'--linux-supervisor',
                  str(control_read),str(status_write),str(environment_read),
                  '1' if target_session else '0','--',*target]
        if close_fds:
            kwargs['pass_fds']=pass_fds+(control_read,status_write,environment_read)
        # Loader and Python environment settings for the target must not run
        # inside the ownership supervisor itself.
        kwargs['env']=os.environ.copy()
        self._expert_control_fd=control_write
        self._expert_command_lock=threading.Lock()
        try:
            super().__init__(launcher,**kwargs)
        except BaseException:
            os.close(control_write);os.close(status_read);os.close(environment_write)
            os.close(control_read);os.close(status_write);os.close(environment_read)
            raise
        finally:
            # The launched supervisor owns these ends after Popen returns.
            for fd in (control_read,status_write,environment_read):
                try:os.close(fd)
                except OSError:pass
        self.args=target
        try:
            while serialized_environment:
                written=os.write(environment_write,serialized_environment)
                serialized_environment=serialized_environment[written:]
        finally:os.close(environment_write)
        try:
            status=b''
            while not status.endswith(b'\n') and len(status)<128:
                part=os.read(status_read,128-len(status))
                if not part:break
                status+=part
        finally:os.close(status_read)
        if status.startswith(b'OK '):
            self._expert_target_pid=int(status[3:].strip())
            return
        self._expert_close_control()
        try:super().wait(timeout=3)
        except subprocess.TimeoutExpired:super().kill();super().wait(timeout=3)
        if status.startswith(b'ERR '):
            number=int(status[4:].strip())
            raise OSError(number,os.strerror(number),target[0])
        raise OSError(errno.EIO,'Linux process supervisor did not report successful startup.',target[0])

    def _expert_command(self, command):
        with self._expert_command_lock:
            fd=self._expert_control_fd
            if fd is None:return
            try:os.write(fd,command)
            except (BrokenPipeError,OSError):pass

    def _expert_stop(self):
        self._expert_command(b'K\n')

    def _expert_close_control(self):
        with self._expert_command_lock:
            fd=self._expert_control_fd
            self._expert_control_fd=None
            if fd is not None:
                try:os.close(fd)
                except OSError:pass

    def send_signal(self, sig):
        if self.poll() is None:self._expert_command(f'S {int(sig)}\n'.encode('ascii'))

    def terminate(self):
        if self.poll() is None:self._expert_stop()

    def kill(self):
        if self.poll() is None:self._expert_stop()


def _proc_identity(pid):
    try:
        with open(f'/proc/{pid}/stat','rb') as stream:
            fields=stream.read().rsplit(b')',1)[1].split()
        return int(fields[1]),int(fields[19])
    except (OSError,ValueError,IndexError):
        return None


def _linux_descendants(root):
    children={};identities={}
    with os.scandir('/proc') as entries:
        for entry in entries:
            if not entry.name.isdigit():continue
            pid=int(entry.name);identity=_proc_identity(pid)
            if identity is None:continue
            identities[pid]=identity;children.setdefault(identity[0],[]).append(pid)
    result=[];pending=list(children.get(root,()))
    while pending:
        pid=pending.pop();result.append((pid,identities[pid][1]))
        pending.extend(children.get(pid,()))
    return result


def _pidfd_signal(pid, start, sig):
    try:fd=os.pidfd_open(pid)
    except ProcessLookupError:return
    try:
        identity=_proc_identity(pid)
        if identity is not None and identity[1]==start:
            signal.pidfd_send_signal(fd,sig)
    except ProcessLookupError:pass
    finally:os.close(fd)


def _kill_linux_descendants(root):
    """Kill a revalidated snapshot through handles immune to later PID reuse."""
    descendants=_linux_descendants(root);handles=[]
    try:
        for pid,start in descendants:
            try:handles.append((pid,start,os.pidfd_open(pid)))
            except ProcessLookupError:pass
        current=dict(_linux_descendants(root))
        for pid,start,fd in handles:
            if current.get(pid)==start:
                try:signal.pidfd_send_signal(fd,signal.SIGKILL)
                except ProcessLookupError:pass
    finally:
        for _,_,fd in handles:os.close(fd)
    return bool(descendants)


def _supervisor_status(fd, kind, number):
    try:os.write(fd,f'{kind} {number}\n'.encode('ascii'))
    finally:os.close(fd)


def _linux_supervisor(control_fd, status_fd, environment_fd, target_session, argv):
    """Run as a dedicated ancestor that detached descendants cannot leave."""
    try:
        serialized_environment=b''
        while True:
            chunk=os.read(environment_fd,65536)
            if not chunk:break
            serialized_environment+=chunk
        os.close(environment_fd)
        environment_pairs=json.loads(serialized_environment)
        target_environment=None if environment_pairs is None else dict(environment_pairs)
        if not Path('/proc/self/stat').is_file():raise OSError(errno.ENOSYS,'procfs is unavailable')
        if not hasattr(os,'pidfd_open') or not hasattr(signal,'pidfd_send_signal'):
            raise OSError(errno.ENOSYS,'pidfds are unavailable')
        probe=os.pidfd_open(os.getpid())
        try:signal.pidfd_send_signal(probe,0)
        finally:os.close(probe)
        libc=ctypes.CDLL(None,use_errno=True)
        if libc.prctl(36,1,0,0,0)!=0:raise OSError(ctypes.get_errno(),'PR_SET_CHILD_SUBREAPER failed')
    except (OSError,ValueError,TypeError) as exc:
        _supervisor_status(status_fd,'ERR',getattr(exc,'errno',None) or errno.ENOSYS)
        return 127

    error_read,error_write=os.pipe()
    os.set_inheritable(error_write,False)
    root=os.fork()
    if root==0:
        os.close(control_fd);os.close(status_fd);os.close(error_read)
        try:
            if target_session:os.setsid()
            os.execvpe(argv[0],argv,os.environ if target_environment is None else target_environment)
        except (OSError,ValueError) as exc:
            try:os.write(error_write,str(getattr(exc,'errno',None) or errno.EINVAL).encode('ascii'))
            finally:os._exit(127)
    os.close(error_write)
    failure=os.read(error_read,32);os.close(error_read)
    if failure:
        os.waitpid(root,0)
        _supervisor_status(status_fd,'ERR',int(failure))
        return 127

    root_identity=_proc_identity(root)
    if root_identity is None:
        _supervisor_status(status_fd,'ERR',errno.ECHILD)
        return 127
    root_start=root_identity[1]
    _supervisor_status(status_fd,'OK',root)
    # The target alone owns its configured standard streams. Closing the
    # supervisor copies preserves normal EOF and communicate() behavior.
    for fd in (0,1,2):
        try:os.close(fd)
        except OSError:pass

    stopping=False;root_status=None;commands=b'';empty_scans=0
    while True:
        while True:
            try:pid,status=os.waitpid(-1,os.WNOHANG)
            except ChildProcessError:break
            if pid<=0:break
            if pid==root:root_status=status;stopping=True
        try:ready,_,_=select.select([control_fd],[],[],.01)
        except InterruptedError:ready=[]
        if ready:
            chunk=os.read(control_fd,256)
            if not chunk:stopping=True
            commands+=chunk
            while b'\n' in commands:
                line,commands=commands.split(b'\n',1)
                if line==b'K':stopping=True
                elif line.startswith(b'S '):
                    try:_pidfd_signal(root,root_start,int(line[2:]))
                    except ValueError:pass
        if stopping:
            if _kill_linux_descendants(os.getpid()):
                empty_scans=0
            else:
                empty_scans+=1
            if empty_scans>=2:
                while root_status is None:
                    try:pid,status=os.waitpid(root,0)
                    except ChildProcessError:break
                    if pid==root:root_status=status
                break
    os.close(control_fd)
    if root_status is None:return 0
    if os.WIFEXITED(root_status):return os.WEXITSTATUS(root_status)
    terminating=os.WTERMSIG(root_status)
    signal.signal(terminating,signal.SIG_DFL);os.kill(os.getpid(),terminating)
    return 128+terminating


def spawn_owned(*args, **kwargs):
    """Popen with non-escapable ownership attached where the OS supports it."""
    if os.name == 'nt':
        kwargs['creationflags'] = kwargs.get('creationflags', 0) | 0x4 | subprocess.CREATE_NO_WINDOW
        process = subprocess.Popen(*args, **kwargs)
    elif sys.platform.startswith('linux'):
        if len(args)!=1:raise TypeError('spawn_owned requires one positional argv sequence on Linux.')
        process=_LinuxOwnedPopen(args[0],**kwargs)
    else:
        return subprocess.Popen(*args,**kwargs)
    try:process._expert_owner = ProcessOwner(process, suspended=True)
    except BaseException:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:stream.close()
        raise
    return process


def finish_owned(process):
    if process is None:return
    owner = getattr(process, '_expert_owner', None)
    if owner is not None:
        owner.close()
        process._expert_owner = None


if __name__=='__main__' and len(sys.argv)>=7 and sys.argv[1]=='--linux-supervisor':
    separator=sys.argv.index('--',6)
    raise SystemExit(_linux_supervisor(int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]),
                                      sys.argv[5]=='1',sys.argv[separator+1:]))
