"""Versioned, checksummed recovery snapshots. Original files are never autosaved."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import time
from .profile_storage import ProfileDirectory


class InstanceLock:
    """An OS lock, released even after a crash; one writer per user profile."""
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.stream = (directory / 'instance-0.3.lock').open('a+b')
        try:
            self.stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Locking past EOF is supported. Inspect/initialize only AFTER
            # acquisition: Windows denies reads of another owner's locked byte.
            if os.fstat(self.stream.fileno()).st_size == 0:
                self.stream.write(b'0'); self.stream.flush()
        except (OSError, BlockingIOError):
            self.stream.close()
            raise RuntimeError('ExpertIDLE уже открыт с этим профилем. Закрой другое окно или используй EXPERTIDLE_CONFIG_DIR.')

    def close(self):
        if self.stream.closed: return
        if os.name == 'nt':
            import msvcrt
            self.stream.seek(0); msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
        self.stream.close()


class RecoveryStore:
    LIMIT = 80 * 1024 * 1024
    def __init__(self, directory: Path):
        self.profile = ProfileDirectory(directory)
        self.storage = self.profile.child('recovery-v3')
        self.directory = self.storage.path
        self.errors: list[str] = []

    @staticmethod
    def _encode(payload):
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

    def save(self, documents: list[dict], active=0, *, clean_exit=False):
        if len(documents) > 100: raise ValueError('Слишком много буферов для восстановления (максимум 100).')
        payload = {'schema': 1, 'version': '0.3.0', 'time': time.time(), 'active': active, 'documents': documents}
        if clean_exit:
            payload['clean_exit'] = True
        raw = self._encode(payload)
        if len(raw) > self.LIMIT: raise ValueError('Снимок восстановления превышает 80 МиБ.')
        wrapper = {'payload': payload, 'sha256': hashlib.sha256(raw).hexdigest()}
        # Preserve the last *valid* generation, not an already corrupted file.
        try:
            current = self.storage.read_bytes('session.json')
            self._decode(current)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        else:
            self.storage.atomic_write('previous.json', current)
        self.storage.atomic_write('session.json', self._encode(wrapper))
        return payload['time']

    def _decode(self, raw: bytes):
        if len(raw) > self.LIMIT + 1024: raise ValueError('Снимок слишком большой.')
        wrapper = json.loads(raw)
        payload = wrapper['payload']
        if wrapper.get('sha256') != hashlib.sha256(self._encode(payload)).hexdigest():
            raise ValueError('Контрольная сумма снимка не совпадает.')
        if payload.get('schema') != 1 or not isinstance(payload.get('documents'), list):
            raise ValueError('Неизвестный формат снимка.')
        for doc in payload['documents']:
            if not isinstance(doc, dict) or not isinstance(doc.get('text'), str):
                raise ValueError('Повреждён буфер восстановления.')
            if doc.get('path') is not None and not isinstance(doc['path'], str):
                raise ValueError('Повреждён путь файла.')
        return payload

    def load(self):
        self.errors = []
        for name in ('session.json', 'previous.json'):
            try:
                raw = self.storage.read_bytes(name)
            except FileNotFoundError:
                continue
            except OSError as exc:
                self.errors.append(f'{name}: {exc}')
                continue
            try: return self._decode(raw)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.errors.append(f'{name}: {exc}')
        return None

    def clear(self):
        for name in ('session.json', 'previous.json'):
            self.storage.unlink(name, missing_ok=True)

    def decline_current(self, name: str):
        self.storage.replace('session.json', name)

    def close(self):
        self.storage.close()
        self.profile.close()


class SnapshotService:
    """Single writer with coalescing; durable flush is explicit at clean shutdown."""
    def __init__(self, store):
        import queue, threading
        self.store=store;self.events=queue.Queue();self.condition=threading.Condition()
        self.pending=None;self.writing=False;self.closed=False;self.serial=0;self.finished=0;self.error=None
        self.thread=threading.Thread(target=self._run,daemon=True,name='ExpertIDLE-recovery');self.thread.start()
    def submit(self,documents,active=0,*,clean_exit=False):
        with self.condition:
            self.serial+=1;self.pending=(self.serial,documents,active,clean_exit);self.condition.notify()
            return self.serial
    def _run(self):
        while True:
            with self.condition:
                while self.pending is None and not self.closed:self.condition.wait()
                if self.pending is None and self.closed:return
                serial,documents,active,clean_exit=self.pending;self.pending=None;self.writing=True
            try:
                timestamp=self.store.save(documents,active,clean_exit=clean_exit);error=None
                self.events.put({'ok':True,'time':timestamp,'serial':serial})
            except Exception as exc:
                error=str(exc);self.events.put({'ok':False,'error':error,'serial':serial})
            with self.condition:
                self.writing=False;self.finished=serial;self.error=error;self.condition.notify_all()
    def flush(self,timeout=5):
        deadline=time.monotonic()+timeout
        with self.condition:
            target=self.serial
            while self.finished<target:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise TimeoutError('Снимок восстановления не записан за отведённое время.')
                self.condition.wait(remaining)
            if self.error:raise OSError(self.error)
    def close(self):
        try:self.flush()
        finally:
            with self.condition:self.closed=True;self.condition.notify_all()
            self.thread.join(timeout=2)
