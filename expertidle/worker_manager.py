"""Lazy, bounded execution workers with authenticated IPC and owned lifetimes."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hmac
import logging
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
import uuid

from .worker_protocol import (PROTOCOL, ProtocolError, decode_message, encode_message,
                              negotiate, read_message, request, response)


class WorkerBusy(RuntimeError):
    """Explicit overload; an accepted terminal result is never silently dropped."""


@dataclass(frozen=True)
class WorkerLimits:
    max_workers: int = 3
    max_tasks: int = 16
    max_results: int = 32
    max_partial_results: int = 8
    output_bytes_per_stream: int = 128 * 1024
    timeout_seconds: float = 60.0
    startup_seconds: float = 10.0

    def __post_init__(self):
        for key, low, high in (('max_workers', 1, 3), ('max_tasks', 1, 64),
                               ('max_results', 1, 64), ('max_partial_results', 1, 32),
                               ('output_bytes_per_stream', 1024, 128 * 1024)):
            value = getattr(self, key)
            if type(value) is not int or not low <= value <= high:raise ValueError('Invalid worker limit: ' + key)
        for key in ('timeout_seconds', 'startup_seconds'):
            value = getattr(self, key)
            if type(value) not in (int, float) or not .1 <= value <= 3600:
                raise ValueError('Invalid worker time limit: ' + key)


@dataclass
class WorkerEvent:
    message: dict
    stdout: str = ''
    stderr: str = ''
    output_truncated: bool = False
    stale: bool = False
    exit_code: int | None = None


@dataclass
class _Job:
    message: dict
    cwd: str | None
    timeout: float
    latest_key: str | None
    cancelled: threading.Event = field(default_factory=threading.Event)
    phase: str = 'queued'
    stale: bool = False
    process: object = None
    reason: str = 'CANCELLED'


class _OutputTail:
    def __init__(self, limit):
        self.limit = limit
        self.data = bytearray()
        self.truncated = False

    def read(self, stream):
        try:
            while True:
                chunk = stream.read1(8192)
                if not chunk:break
                self.data.extend(chunk)
                if len(self.data) > self.limit:
                    del self.data[:len(self.data) - self.limit]
                    self.truncated = True
        except (OSError, ValueError):pass
        finally:stream.close()

    def text(self):return self.data.decode('utf-8', errors='replace')


class WorkerManager:
    """Constructing a manager starts no threads, subprocesses or polling timers.

    Each accepted job reserves one terminal-result slot. Progress is coalesced
    to one message per job. Finished jobs retain at most 256 KiB of output each;
    32 result slots therefore retain at most 8 MiB of stdout/stderr altogether.
    """
    def __init__(self, *, limits=None, notify=None, worker_entry=None):
        self.limits = limits or WorkerLimits()
        self.notify = notify
        self.worker_entry = str(worker_entry or Path(__file__).with_name('worker_runtime.py'))
        self.session_id = uuid.uuid4().hex
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._pending = deque()
        self._jobs = {}
        self._active = {}
        self._threads = set()
        self._terminal = deque()
        self._progress = {}
        self._partial = deque()
        self._latest = {}
        self._closed = False

    def _notify(self):
        if self.notify is not None:
            try:self.notify()
            except Exception:logging.exception('Worker notification callback failed')

    def submit(self, kind, payload=None, *, project_id, interpreter=None,
               document_id=None, revision=0, run_id=None, cwd=None, latest_key=None, timeout=None):
        if latest_key is not None and (type(latest_key) is not str or not 1 <= len(latest_key) <= 4096):
            raise ValueError('latest_key must be a bounded string')
        timeout = self.limits.timeout_seconds if timeout is None else timeout
        if type(timeout) not in (int, float) or not .1 <= timeout <= 3600:
            raise ValueError('Worker deadline must be between .1 and 3600 seconds')
        message = request(kind, session_id=self.session_id, project_id=project_id,
                          payload=payload, interpreter=str(interpreter or sys.executable),
                          document_id=document_id, revision=revision, run_id=run_id or uuid.uuid4().hex)
        # Snapshot validated data; later mutations of a caller's dict cannot
        # change an already accepted task or grow its retained memory.
        message = decode_message(encode_message(message)[4:])
        with self._lock:
            if self._closed:raise RuntimeError('Worker manager is closed.')
            if len(self._jobs) >= self.limits.max_results:
                raise WorkerBusy('Результаты ещё не прочитаны. Дождитесь обработки текущих задач.')
            if len(self._pending) >= self.limits.max_tasks:
                # Superseding the same pending operation may free a queue slot.
                replacing = latest_key is not None and any(j.latest_key == latest_key for j in self._pending)
                if not replacing:raise WorkerBusy('Очередь рабочих задач заполнена.')
            if latest_key is not None:
                for old in list(self._jobs.values()):
                    if old.latest_key == latest_key:
                        old.stale = True
                        self._cancel_locked(old, 'STALE')
                self._latest[latest_key] = message['request_id']
            job = _Job(message, str(cwd) if cwd is not None else None, float(timeout), latest_key)
            self._jobs[message['request_id']] = job
            self._pending.append(job)
            self._pump_locked()
        self._notify()
        return message['request_id']

    def _pump_locked(self):
        while not self._closed and self._pending and len(self._active) < self.limits.max_workers:
            job = self._pending.popleft()
            identity = job.message['request_id']
            job.phase = 'starting'
            self._active[identity] = job
            thread = threading.Thread(target=self._work, args=(job,), daemon=True,
                                      name='ExpertIDLE-worker-' + identity[:8])
            self._threads.add(thread)
            thread.start()

    def _finish_locked(self, job, event):
        identity = job.message['request_id']
        if job.phase == 'finished':return
        job.phase = 'finished'
        job.message = dict(job.message, payload={})
        self._progress.pop(identity, None)
        self._terminal.append((job, event))

    def _cancel_locked(self, job, reason):
        if job.phase == 'finished':return
        job.reason = reason
        job.cancelled.set()
        if job.phase == 'queued':
            self._pending.remove(job)
            self._finish_locked(job, WorkerEvent(response(job.message, 'cancelled', payload={'reason': reason})))

    def cancel(self, identity):
        with self._lock:
            job = self._jobs.get(identity)
            if job is None or job.phase == 'finished':return False
            self._cancel_locked(job, 'CANCELLED')
        self._notify()
        return True

    def invalidate(self, *, project_id=None, document_id=None):
        if project_id is None and document_id is None:raise ValueError('Specify the invalidated context.')
        with self._lock:
            for job in list(self._jobs.values()):
                message = job.message
                if project_id is not None and message['project_id'] != project_id:continue
                if document_id is not None and message['document_id'] != document_id:continue
                job.stale = True
                self._cancel_locked(job, 'STALE')
        self._notify()

    @staticmethod
    def _check_job(job, deadline):
        if job.cancelled.is_set():raise ProtocolError(job.reason, 'Worker operation cancelled.')
        if time.monotonic() >= deadline:raise ProtocolError('TIMEOUT', 'Worker deadline exceeded.')

    def _connect(self, server, job, token, deadline):
        end = min(deadline, time.monotonic() + self.limits.startup_seconds)
        attempts = 0
        while True:
            self._check_job(job, end)
            if job.process.poll() is not None:raise ProtocolError('WORKER_EXIT', 'Worker exited before authentication.')
            try:connection, _ = server.accept()
            except socket.timeout:continue
            attempts += 1
            reader = None
            authenticated = False
            try:
                connection.settimeout(min(.5, max(.01, end - time.monotonic())))
                reader = connection.makefile('rb', buffering=0)
                hello = read_message(reader)
                if (hello is None or hello['kind'] != 'worker.hello' or hello['session_id'] != self.session_id
                        or type(hello['payload'].get('token')) is not str
                        or not hmac.compare_digest(hello['payload']['token'], token)):
                    raise ProtocolError('AUTHENTICATION_FAILED', 'Worker authentication failed.')
                authenticated = True
                negotiate(hello['payload'].get('protocols'))
                connection.settimeout(min(2., max(.01, deadline - time.monotonic())))
                connection.sendall(encode_message(job.message))
                return connection, reader
            except (OSError, ProtocolError):
                if reader is not None:reader.close()
                connection.close()
                if authenticated:raise
                if attempts >= 16:raise ProtocolError('AUTHENTICATION_FAILED', 'Too many invalid worker connections.')

    def _publish_partial(self, job, message, deadline):
        # Partial data is reliable. Only replaceable progress metrics coalesce;
        # a slow UI applies backpressure instead of losing test/trace batches.
        with self._condition:
            while len(self._partial) >= self.limits.max_partial_results:
                self._check_job(job, deadline)
                self._condition.wait(.05)
            self._check_job(job, deadline)
            self._partial.append((job, WorkerEvent(message)))
        self._notify()

    def _run(self, job, stdout, stderr):
        from .process_owner import ProcessOwner, spawn_owned, finish_owned
        from .runtime import console_python
        deadline = time.monotonic() + job.timeout
        owner = reader = connection = None
        readers = []
        process = None
        result = None
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(('127.0.0.1', 0));server.listen(4);server.settimeout(.05)
            token = secrets.token_hex(32)
            environment = os.environ.copy()
            environment.pop('EXPERTIDLE_SESSION_TOKEN', None)
            environment.update(EXPERTIDLE_WORK_TOKEN=token, EXPERTIDLE_WORK_SESSION=self.session_id,
                               PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
            flags = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
            try:
                self._check_job(job, deadline)
                # OS process creation may stall. Never hold the queue/result
                # lock here: GUI drain/submit/cancel must remain available.
                # close() owns this supervision thread and waits for its
                # cleanup, including cancellation during the suspended spawn.
                process = spawn_owned([console_python(job.message['interpreter']), '-I', '-X', 'utf8', '-u',
                    self.worker_entry, '--port', str(server.getsockname()[1])],
                    cwd=job.cwd, env=environment, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, **flags)
                # No operation is sent until the process belongs to our Job /
                # process group. The runtime waits for authentication first.
                owner = getattr(process, '_expert_owner', None) or ProcessOwner(process)
                with self._lock:job.process = process
                self._check_job(job, deadline)
                for tail, stream in ((stdout, process.stdout), (stderr, process.stderr)):
                    thread = threading.Thread(target=tail.read, args=(stream,), daemon=True)
                    readers.append(thread);thread.start()
                connection, reader = self._connect(server, job, token, deadline)
                with self._lock:job.message = dict(job.message, payload={})
                while result is None:
                    self._check_job(job, deadline)
                    ready, _, _ = select.select([connection], [], [], .05)
                    if not ready:
                        if process.poll() is not None:raise ProtocolError('WORKER_EXIT', 'Worker exited without a terminal result.')
                        continue
                    connection.settimeout(min(2., max(.01, deadline - time.monotonic())))
                    try:message = read_message(reader)
                    except (ConnectionResetError, BrokenPipeError) as exc:
                        raise ProtocolError('WORKER_EXIT', 'Worker disconnected without a complete result.') from exc
                    if message is None:raise ProtocolError('WORKER_EXIT', 'Worker closed its control channel.')
                    for key in ('request_id', 'session_id', 'project_id', 'document_id', 'revision', 'run_id', 'interpreter', 'kind'):
                        if message.get(key) != job.message.get(key):
                            raise ProtocolError('CONTEXT_MISMATCH', 'Worker result belongs to another operation.')
                    status = message.get('status')
                    if status not in ('started', 'progress', 'partial', 'completed', 'failed', 'cancelled'):
                        raise ProtocolError('INVALID_STATUS', 'Worker response has no status.')
                    if status in ('completed', 'failed', 'cancelled'):result = message
                    elif status == 'partial':self._publish_partial(job, message, deadline)
                    else:
                        with self._lock:
                            job.phase = 'running'
                            self._progress[job.message['request_id']] = WorkerEvent(message)
                        self._notify()
                # A terminal message is not proof that its process has exited.
                while process.poll() is None:
                    self._check_job(job, deadline)
                    try:process.wait(timeout=.05)
                    except subprocess.TimeoutExpired:continue
                if process.returncode != 0:
                    raise ProtocolError('WORKER_EXIT', 'Worker returned an unsuccessful process exit code.')
                return result, process.returncode
            finally:
                if reader is not None:reader.close()
                if connection is not None:connection.close()
                if owner is not None:
                    owner.close();finish_owned(process)
                elif process is not None and process.poll() is None:
                    process.kill();process.wait(timeout=3)
                for thread in readers:thread.join(timeout=3)
                if process is not None:
                    for stream in (process.stdout, process.stderr):
                        # No reader is left running after ownership cleanup.
                        if stream is not None and not stream.closed:stream.close()

    def _work(self, job):
        stdout = _OutputTail(self.limits.output_bytes_per_stream)
        stderr = _OutputTail(self.limits.output_bytes_per_stream)
        try:
            message, code = self._run(job, stdout, stderr)
        except ProtocolError as exc:
            cancelled = exc.code in ('CANCELLED', 'STALE')
            message = response(job.message, 'cancelled' if cancelled else 'failed',
                               payload={'reason': exc.code},
                               error=None if cancelled else {'code': exc.code, 'message': str(exc)})
            code = job.process.poll() if job.process is not None else None
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            timeout = isinstance(exc, TimeoutError)
            message = response(job.message, 'failed', error={
                'code': 'TIMEOUT' if timeout else 'START_OR_CHANNEL_FAILED',
                'message': 'Рабочий процесс превысил время ожидания.' if timeout else 'Не удалось запустить рабочий процесс или прочитать его канал.'})
            code = job.process.poll() if job.process is not None else None
        except Exception:
            logging.exception('Internal worker supervision failure')
            message = response(job.message, 'failed', error={
                'code': 'SUPERVISION_FAILED', 'message': 'Ошибка управления рабочим процессом.'})
            code = job.process.poll() if job.process is not None else None
        event = WorkerEvent(message, stdout.text(), stderr.text(), stdout.truncated or stderr.truncated,
                            exit_code=code)
        with self._lock:
            self._finish_locked(job, event)
            self._active.pop(job.message['request_id'], None)
            self._threads.discard(threading.current_thread())
            job.process = None
            self._pump_locked()
        self._notify()

    def drain(self, limit=64):
        result = []
        with self._lock:
            while self._partial and len(result) < limit:
                job, event = self._partial.popleft()
                event.stale = job.stale
                result.append(event)
            self._condition.notify_all()
            while self._terminal and len(result) < limit:
                job, event = self._terminal.popleft()
                event.stale = job.stale
                identity = job.message['request_id']
                self._jobs.pop(identity, None)
                if job.latest_key is not None and self._latest.get(job.latest_key) == identity:
                    self._latest.pop(job.latest_key, None)
                result.append(event)
            while self._progress and len(result) < limit:
                identity = next(iter(self._progress))
                event = self._progress.pop(identity)
                event.stale = self._jobs[identity].stale
                result.append(event)
        return result

    def stats(self):
        with self._lock:
            return {'active': len(self._active), 'queued': len(self._pending),
                    'retained': len(self._jobs), 'terminal': len(self._terminal),
                    'partial': len(self._partial),
                    'threads': len(self._threads), 'closed': self._closed}

    def close(self):
        with self._lock:
            self._closed = True
            for job in list(self._jobs.values()):self._cancel_locked(job, 'CANCELLED')
            threads = list(self._threads)
        deadline = time.monotonic() + 5
        for thread in threads:
            if thread is not threading.current_thread():thread.join(timeout=max(0, deadline - time.monotonic()))
        self._notify()
        if any(thread is not threading.current_thread() and thread.is_alive() for thread in threads):
            raise TimeoutError('Owned workers have not finished cleanup.')
        self.notify = None

    def __enter__(self):return self
    def __exit__(self, *args):self.close()
