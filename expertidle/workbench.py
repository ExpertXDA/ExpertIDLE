"""Bounded text operations. Edited source is data, never executed.

Regex and optional formatter calls are supervised in disposable workers by
WorkbenchService; do not call a user regex in the GUI thread.
"""
from __future__ import annotations
import re
import difflib
import os
import subprocess
from pathlib import Path

MAX_SOURCE = 2 * 1024 * 1024
MAX_MATCHES = 5000
MAX_RESULT = 4 * 1024 * 1024


def compile_search(needle,*,case=False,whole=False,regex=False):
    if len(needle)>2048:raise ValueError('Поисковый запрос слишком длинный (максимум 2048 символов).')
    pattern=needle if regex else re.escape(needle)
    if whole:pattern=r'(?<!\w)(?:'+pattern+r')(?!\w)'
    return re.compile(pattern,re.MULTILINE|(0 if case else re.IGNORECASE))


def search_text(source: str, needle: str, *, case: bool = False,
                whole: bool = False, regex: bool = False,
                replacement: str | None = None, limit: int = MAX_MATCHES, only_index: int | None = None) -> dict:
    if len(source) > MAX_SOURCE:
        raise ValueError('Поиск ограничен текстом до 2 млн символов.')
    if len(needle) > 2048:
        raise ValueError('Поисковый запрос слишком длинный (максимум 2048 символов).')
    if not needle:
        return {'matches': [], 'limited': False, 'count': 0}
    compiled = compile_search(needle,case=case,whole=whole,regex=regex)
    matches = []
    objects = []
    for match in compiled.finditer(source):
        if len(matches) >= limit:
            return {'matches': matches, 'count': len(matches), 'limited': True}
        matches.append([match.start(), match.end()])
        if replacement is not None:
            objects.append(match)
    result = {'matches': matches, 'count': len(matches), 'limited': False}
    if replacement is not None:
        parts = []; previous = 0; length = 0
        selected = objects if only_index is None else objects[only_index:only_index+1]
        for match in selected:
            value = match.expand(replacement) if regex else replacement
            chunk = source[previous:match.start()] + value
            length += len(chunk)
            if length > MAX_RESULT:
                raise ValueError('Результат замены слишком большой. Текст не изменён.')
            parts.append(chunk); previous = match.end()
        parts.append(source[previous:]); text = ''.join(parts)
        if len(text) > MAX_RESULT:
            raise ValueError('Результат замены слишком большой. Текст не изменён.')
        result['text'] = text
        result['replaced'] = len(selected)
    return result


def qt_ranges(source: str, spans: list) -> list[tuple[int, int]]:
    """Convert many Unicode offsets to UTF-16 in one forward pass."""
    positions = sorted({p for pair in spans for p in pair})
    mapping = {}; previous = 0; offset = 0
    for position in positions:
        if not 0 <= position <= len(source):
            raise ValueError('Некорректная позиция совпадения.')
        offset += len(source[previous:position].encode('utf-16-le')) // 2
        mapping[position] = offset; previous = position
    return [(mapping[a], mapping[b]) for a, b in spans]


def format_source(source: str, interpreter: str, filename: str,
                  tool: str = 'auto', timeout: float = 10) -> dict:
    if len(source) > MAX_SOURCE:
        raise ValueError('Форматирование ограничено текстом до 2 млн символов.')
    if tool not in ('auto', 'ruff', 'black'):
        raise ValueError('Неизвестный форматировщик.')
    python = Path(interpreter)
    if python.name.casefold() == 'pythonw.exe':
        python = python.with_name('python.exe')
    if not python.is_file():
        raise ValueError('Выбранный интерпретатор Python не найден.')
    filename = str(Path(filename).resolve())
    cwd = Path(filename).parent
    if not cwd.is_dir():
        raise ValueError('Папка файла не найдена.')
    candidates = ('ruff', 'black') if tool == 'auto' else (tool,)
    env = os.environ.copy(); env['PYTHONIOENCODING'] = 'utf-8'; env['PYTHONUTF8'] = '1'
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    for candidate in candidates:
        args = ['format', '--no-cache', '--stdin-filename', filename, '-'] if candidate == 'ruff' else ['--quiet', '--stdin-filename', filename, '-']
        # No shell; '-' means stdin, so the original file is never written.
        result = subprocess.run([str(python), '-I', '-m', candidate, *args],
            input=source.encode('utf-8'), capture_output=True, cwd=cwd, env=env,
            timeout=timeout, **options)
        error = result.stderr.decode('utf-8', 'replace')
        if result.returncode:
            if 'No module named ' + candidate in error:
                continue
            raise ValueError((candidate.title() + ': ' + error.strip())[:2500])
        text = result.stdout.decode('utf-8').replace('\r\n', '\n')
        if len(text) > MAX_RESULT:
            raise ValueError('Ответ форматировщика слишком большой. Текст не изменён.')
        diff = ''.join(difflib.unified_diff(source.splitlines(True), text.splitlines(True), fromfile='До форматирования', tofile='После форматирования'))
        return {'text': text, 'tool': candidate, 'changed': text != source, 'diff': diff[:300000], 'diff_limited': len(diff)>300000}
    raise ValueError('Ruff/Black не найден в выбранном интерпретаторе. Установите один из них в это окружение; ExpertIDLE ничего не устанавливает автоматически.')
