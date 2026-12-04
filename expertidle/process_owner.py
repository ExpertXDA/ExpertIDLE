"""Ownership of a single worker process tree; no process-name based killing."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time


class ProcessOwner:
    """Windows Job Object or a new POSIX process group owned by this worker.

    Construct immediately after spawn, before sending a worker its request.
    Closing the owner also removes descendants left after the root has exited.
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
            else:
                # The group remains ours even if its root has already exited.
                try:os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:pass
            if self.process.poll() is None:
                try:self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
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


def spawn_owned(*args, **kwargs):
    """Popen with Windows ownership attached BEFORE any launcher can spawn."""
    if os.name != 'nt':return subprocess.Popen(*args, **kwargs)
    kwargs['creationflags'] = kwargs.get('creationflags', 0) | 0x4 | subprocess.CREATE_NO_WINDOW
    process = subprocess.Popen(*args, **kwargs)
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
