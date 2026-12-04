"""Crash-recoverable update of stable launcher files, separate from user data.

Call under the installation maintenance lock. The activation pointer is the commit
record. A crash before a matching pointer rolls the launcher back on the next run.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
from .storage import atomic_write
from .distribution import MARKER, PRODUCT

STABLE_FILES = ('launch.pyw', 'runtime_host.py', 'uninstall_cleanup.py',
                'ExpertIDLE.exe', 'ExpertIDLE.ico', 'launcher.ini')
JOURNAL_NAME = '.launcher-transaction'
MAX_BACKUP_BYTES = 20 * 1024 * 1024


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_root(root: Path) -> Path:
    root = Path(root)
    if root.is_symlink():
        raise ValueError('Каталог установки не должен быть символической ссылкой')
    root = root.resolve()
    data = json.loads((root / MARKER).read_text(encoding='utf-8'))
    if data.get('product') != PRODUCT or data.get('schema') != 1:
        raise ValueError('Неверный маркер установки')
    return root


def _safe_file(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Небезопасный файл запуска: ' + path.name)


class LauncherTransaction:
    def __init__(self, root: Path):
        self.root = _validate_root(root)
        self.directory = self.root / JOURNAL_NAME
        self.record: dict | None = None

    def prepare(self, new_files: dict[str, bytes], new_state: dict) -> None:
        if self.directory.exists():
            raise RuntimeError('Нужно восстановить предыдущую транзакцию установки')
        if set(new_files) != set(STABLE_FILES):
            raise ValueError('Неполный набор файлов запуска')
        if sum(map(len, new_files.values())) > MAX_BACKUP_BYTES:
            raise ValueError('Слишком большой набор файлов запуска')
        old_state = self.root / 'current.json'
        _safe_file(old_state)
        self.directory.mkdir()
        old = {}
        try:
            total = 0
            for name in (*STABLE_FILES, 'current.json'):
                path = self.root / name
                _safe_file(path)
                if path.exists():
                    total += path.stat().st_size
                    if total > MAX_BACKUP_BYTES:
                        raise ValueError('Слишком большой резервный набор запуска')
                    content = path.read_bytes()
                    atomic_write(self.directory / (name + '.old'), content)
                    old[name] = {'exists': True, 'sha256': digest(content)}
                else:
                    old[name] = {'exists': False}
            self.record = {'schema': 1, 'product': PRODUCT, 'old': old,
                           'new': {k: digest(v) for k, v in new_files.items()},
                           'target': {k: new_state[k] for k in ('version', 'release', 'runtime', 'base_python', 'desktop_shortcut', 'python_dll') if k in new_state}}
            atomic_write(self.directory / 'journal.json', json.dumps(self.record, ensure_ascii=False).encode('utf-8'))
        except BaseException:
            shutil.rmtree(self.directory)
            raise

    def apply(self, new_files: dict[str, bytes]) -> None:
        if self.record is None:
            raise RuntimeError('Транзакция не подготовлена')
        if {k: digest(v) for k, v in new_files.items()} != self.record['new']:
            raise ValueError('Набор запуска изменился после проверки')
        for name in STABLE_FILES:
            _safe_file(self.root / name)
            atomic_write(self.root / name, new_files[name])

    def rollback(self) -> dict | None:
        record = self.record or self._read_record()
        # Validate ALL backups before restoring anything. A corrupt journal is
        # a visible recovery error, not a reason to delete the active installation.
        backups = {}
        for name, info in record['old'].items():
            _safe_file(self.root / name)
            if info['exists']:
                source = self.directory / (name + '.old')
                _safe_file(source)
                data = source.read_bytes()
                if digest(data) != info['sha256']:
                    raise ValueError('Повреждена резервная копия: ' + name)
                backups[name] = data
        for name in (*STABLE_FILES, 'current.json'):
            if name in backups:
                atomic_write(self.root / name, backups[name])
            else:
                (self.root / name).unlink(missing_ok=True)
        state = json.loads(backups['current.json']) if 'current.json' in backups else None
        shutil.rmtree(self.directory)
        self.record = None
        return state

    def _read_record(self) -> dict:
        if self.directory.is_symlink():
            raise ValueError('Небезопасный журнал транзакции')
        path = self.directory / 'journal.json'
        _safe_file(path)
        if not path.exists():
            # A crash during backup creation precedes all writes to stable files.
            raise RuntimeError('Незавершённая подготовка резервной копии')
        if path.stat().st_size > 65536:
            raise ValueError('Слишком большой журнал транзакции')
        record = json.loads(path.read_bytes())
        if record.get('schema') != 1 or record.get('product') != PRODUCT:
            raise ValueError('Некорректный журнал транзакции')
        if set(record.get('old', {})) != set(STABLE_FILES) | {'current.json'} or set(record.get('new', {})) != set(STABLE_FILES):
            raise ValueError('Недопустимые пути в журнале транзакции')
        if not isinstance(record.get('target'), dict) or not {'version','release','runtime'} <= record['target'].keys():
            raise ValueError('Нет целевого состояния транзакции')
        for item in record['old'].values():
            if not isinstance(item, dict) or type(item.get('exists')) is not bool:
                raise ValueError('Повреждён журнал транзакции')
        self.record = record
        return record

    def committed(self) -> bool:
        record = self.record or self._read_record()
        try:
            state = json.loads((self.root / 'current.json').read_bytes())
            return (all(state.get(k) == v for k, v in record['target'].items())
                    and all(not (self.root / n).is_symlink()
                            and digest((self.root / n).read_bytes()) == h for n, h in record['new'].items()))
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def finish(self) -> None:
        if not self.committed():
            raise RuntimeError('Активация не подтверждена')
        shutil.rmtree(self.directory)
        self.record = None

    def recover(self) -> str:
        if not self.directory.exists():
            return 'none'
        if self.directory.is_symlink():
            raise ValueError('Небезопасный журнал транзакции')
        if not (self.directory / 'journal.json').exists():
            # There can be only .old backups before the journal is written.
            allowed = {name + '.old' for name in (*STABLE_FILES, 'current.json')}
            if any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in self.directory.iterdir()):
                raise ValueError('Неизвестное содержимое незавершённой транзакции')
            shutil.rmtree(self.directory)
            return 'discarded_incomplete_backup'
        if self.committed():
            self.finish()
            return 'completed_committed_update'
        self.rollback()
        return 'rolled_back_interrupted_update'
