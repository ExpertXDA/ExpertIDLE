"""Small non-executable protocol for the native setup window and Python worker."""
from __future__ import annotations
import configparser
import datetime
import os
from pathlib import Path
import re
from .storage import atomic_write

class InstallCancelled(RuntimeError):
    pass


def check_cancel(path: Path | None) -> None:
    if path is not None and path.is_file():
        raise InstallCancelled('Установка отменена. Рабочая версия и пользовательские данные сохранены.')


def write_native_status(path: Path | None, *, status: str, message: str, phase: str,
                        percent: int = 0, log: str = '', cancellable: bool = True) -> None:
    if path is None:
        return
    if status not in {'working', 'done', 'error', 'cancelled'}:
        raise ValueError('Неверный статус установки')
    def clean(value):
        return str(value).replace('\x00', '').replace('\r', ' ').replace('\n', ' ')[:4096]
    values = dict(status=status, message=clean(message), phase=clean(phase),
                  percent=str(max(0, min(100, int(percent)))), log=clean(log),
                  cancellable='1' if cancellable else '0')
    content = '[Worker]\r\n' + ''.join(k + '=' + v + '\r\n' for k, v in values.items())
    atomic_write(path, content.encode('utf-16'))


def redact(text: str, *, profile: str | None = None) -> str:
    """Filter common credentials and the user home before diagnostic output."""
    text = re.sub(r'(?i)(https?://)[^\s/@:]+(?::[^\s/@]*)?@', r'\1<credentials>@', text)
    text = re.sub(r'(?i)((?:access[_-]?token|api[_-]?key|password|passwd|secret|authorization)\s*[:=]\s*)(?:Bearer\s+)?[^\s\"\'&,;]+', r'\1<redacted>', text)
    text = re.sub(r'(?i)([?&](?:token|key|sig|signature)=)[^&#\s]+', r'\1<redacted>', text)
    home = profile if profile is not None else os.environ.get('USERPROFILE', str(Path.home()))
    if home and len(home) > 2:
        text = re.sub(re.escape(home), '%USERPROFILE%', text, flags=re.IGNORECASE)
    # Keep diagnostics useful without retaining a Windows account name.
    text = re.sub(r'(?i)[a-z]:\\Users\\[^\\\s]+', r'%USERPROFILE%', text)
    return text


def log_event(path: Path, stage: str, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 8 * 1024 * 1024:
        atomic_write(path, path.read_bytes()[-2 * 1024 * 1024:])
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with path.open('a', encoding='utf-8', errors='replace') as output:
        output.write(f'{now} [{stage}] {redact(message)}\n')
