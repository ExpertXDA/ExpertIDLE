"""Cancellable workbench tasks with bounded queues and hard worker deadlines."""
from __future__ import annotations
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
from .runtime import console_python
from .process_owner import spawn_owned,finish_owned


class WorkbenchService:
    def __init__(self):
        self.tasks = queue.Queue(maxsize=16); self.results = queue.Queue(maxsize=32)
        self.closed = threading.Event(); self.serial = 0; self.process = None
        self.process_lock = threading.Lock()
        self.start_lock = threading.Lock()
        self.thread = threading.Thread(target=self._work, daemon=True, name='ExpertIDLE-workbench')

    def submit(self, action, **data):
        with self.start_lock:
            if self.closed.is_set():raise RuntimeError('Сервис задач закрыт.')
            self.serial += 1; request = dict(data, id=self.serial, action=action)
            try:
                self.tasks.put_nowait(request)
            except queue.Full:
                raise RuntimeError('Очередь задач заполнена. Повторите после завершения текущего действия.')
            if self.thread.ident is None:self.thread.start()
            return self.serial

    def _work(self):
        while not self.closed.is_set():
            request = self.tasks.get()
            if request is None:return
            backlog = [request]
            while not self.tasks.empty():
                try: backlog.append(self.tasks.get_nowait())
                except queue.Empty: break
            for index, request in enumerate(backlog):
                if self.closed.is_set(): break
                if request['action'] == 'search' and any(r['action'] == 'search' for r in backlog[index+1:]):
                    continue
                response = {}
                process = None
                try:
                    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
                    env = os.environ.copy(); env['PYTHONIOENCODING'] = 'utf-8'
                    with self.process_lock:
                        if self.closed.is_set():return
                        process = spawn_owned([console_python(), '-I', str(Path(__file__).with_name('workbench_worker.py'))],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **flags)
                        self.process = process
                    if self.closed.is_set():
                        from .processes import kill_tree
                        kill_tree(process)
                    try:
                        out, error = process.communicate(json.dumps(request, ensure_ascii=True).encode(), timeout=13 if request['action'] == 'format' else 2)
                    except subprocess.TimeoutExpired:
                        from .processes import kill_tree
                        kill_tree(process); process.communicate()
                        raise TimeoutError('Операция заняла слишком много времени и остановлена. Текст не изменён.')
                    if process.returncode:
                        raise RuntimeError(error.decode('utf-8', 'replace')[:1000] or 'Рабочий процесс завершился с ошибкой.')
                    response = json.loads(out)
                except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                    response = {'error': str(exc)}
                finally:
                    finish_owned(process)
                    with self.process_lock:self.process = None
                response.update({key: request.get(key) for key in ('id','action','editor','revision','source','needle','options','filename')})
                if not self.closed.is_set():
                    try: self.results.put_nowait(response)
                    except queue.Full: pass

    def drain(self):
        result = []
        while True:
            try: result.append(self.results.get_nowait())
            except queue.Empty: return result

    def close(self):
        with self.start_lock:
            self.closed.set()
            try:self.tasks.put_nowait(None)
            except queue.Full:pass
        with self.process_lock:process = self.process
        if process and process.poll() is None:
            from .processes import kill_tree
            try: kill_tree(process)
            except OSError: pass
        if self.thread.ident is not None and threading.current_thread() is not self.thread:self.thread.join(timeout=5)
