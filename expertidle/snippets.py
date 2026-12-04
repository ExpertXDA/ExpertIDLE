"""Versioned, bounded snippets. Rendering substitutes literal text, never code."""
from __future__ import annotations

from dataclasses import dataclass
import copy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import uuid

from .worker_protocol import ProtocolLimits, ProtocolError, decode_data, validate_data

MAX_BYTES = 1024 * 1024
MAX_SNIPPETS = 256
LIMITS = ProtocolLimits(max_frame_bytes=MAX_BYTES, max_depth=8, max_nodes=32768, max_string_bytes=65536)
FIELDS = frozenset(('id', 'title', 'scope', 'description', 'body', 'placeholders', 'min_python', 'source'))
MARKER = re.compile(r'\$\{(0|[1-9][0-9]?)\}')


def _text(value, maximum, *, empty=False, multiline=False):
    if type(value) is not str or len(value) > maximum or (not empty and not value):raise ValueError('Недопустимый текст шаблона.')
    if any(ord(c) < 32 and (not multiline or c not in '\n\t') for c in value):raise ValueError('Управляющие символы в шаблоне запрещены.')
    value.encode('utf-8')


def validate_snippet(value, *, user_only=False):
    validate_data(value, LIMITS)
    if type(value) is not dict or set(value) != FIELDS:raise ValueError('Неизвестные или отсутствующие поля шаблона.')
    _text(value['id'], 64)
    if re.fullmatch(r'[a-z][a-z0-9_.-]*', value['id']) is None:raise ValueError('ID шаблона: строчная латиница, цифры, точка, дефис и _.')
    _text(value['title'], 100);_text(value['description'], 1000, empty=True, multiline=True)
    if value['scope'] != 'python' or value['source'] not in ('built-in', 'user'):raise ValueError('Неподдерживаемая область или источник шаблона.')
    if user_only and value['source'] != 'user':raise ValueError('Импорт не может изменять встроенные шаблоны.')
    _text(value['body'], 16384, multiline=True)
    version = value['min_python']
    if type(version) is not list or len(version) != 2 or any(type(n) is not int for n in version) or version[0] != 3 or not 0 <= version[1] <= 15:
        raise ValueError('min_python должен быть [3, minor] в поддерживаемом диапазоне.')
    fields = value['placeholders']
    if type(fields) is not list or len(fields) > 64:raise ValueError('Не более 64 полей в шаблоне.')
    declared = {}
    for field in fields:
        if type(field) is not dict or set(field) != {'id', 'default'} or type(field['id']) is not int or not 0 <= field['id'] <= 64:
            raise ValueError('Поле шаблона содержит только id (0–64) и default.')
        if field['id'] in declared:raise ValueError('Повторный ID поля в списке placeholders.')
        _text(field['default'], 4096, empty=True, multiline=True)
        if field['id'] == 0 and field['default']:raise ValueError('Финальная позиция ${0} должна быть пустой.')
        declared[field['id']] = field['default']
    matches = list(MARKER.finditer(value['body']))
    if len(matches) > 64:raise ValueError('Не более 64 областей полей, включая повторяющиеся маркеры.')
    if '${' in MARKER.sub('', value['body']):raise ValueError('Допустимы только явно объявленные маркеры ${1}…${64} и ${0}.')
    used = {int(match[1]) for match in matches}
    if used != set(declared):raise ValueError('Маркеры body должны совпадать со списком placeholders.')
    if sum(match[1] == '0' for match in matches) > 1:raise ValueError('У шаблона одна финальная позиция.')
    expanded = len(value['body'])
    for match in matches:
        default = declared[int(match[1])]
        leading = re.match(r'[ \t]*', value['body'][:match.start()].rsplit('\n', 1)[-1])[0]
        expanded += len(default) + default.count('\n') * len(leading) - len(match[0])
    if expanded > 65536:raise ValueError('Развёрнутый шаблон превышает 64k символов.')
    return copy.deepcopy(value)


@dataclass(frozen=True)
class RenderedSnippet:
    text: str
    fields: tuple[tuple[int, int, int], ...]
    final: int


def render(value, *, indent='', indent_width=4):
    value = validate_snippet(value)
    if type(indent) is not str or len(indent) > 256 or any(c not in ' \t' for c in indent):raise ValueError('Недопустимый базовый отступ.')
    if type(indent_width) is not int or not 1 <= indent_width <= 8:raise ValueError('Ширина отступа: 1–8.')
    defaults = {field['id']: field['default'] for field in value['placeholders']}
    parts = [];fields = [];size = last = 0;final = None
    for match in MARKER.finditer(value['body']):
        prefix = value['body'][last:match.start()];parts.append(prefix);size += len(prefix)
        identity = int(match[1]);default = defaults[identity]
        line_prefix = value['body'][:match.start()].rsplit('\n', 1)[-1]
        marker_indent = re.match(r'[ \t]*', line_prefix)[0]
        default = default.replace('\n', '\n' + marker_indent)
        if identity:fields.append((identity, size, size + len(default)))
        else:final = size
        parts.append(default);size += len(default);last = match.end()
    parts.append(value['body'][last:]);raw = ''.join(parts)
    if final is None:final = len(raw)
    boundaries = sorted({final} | {p for _, start, end in fields for p in (start, end)})
    mapped = {};out = [];old_start = new_start = cursor = 0
    for index, line in enumerate(raw.split('\n')):
        leading = re.match(r'[ \t]*', line)[0]
        def convert(whitespace):
            columns = len(whitespace.expandtabs(4));levels, remainder = divmod(columns, 4)
            return ' ' * (levels * indent_width + remainder)
        base = indent if index else ''
        prefix = base + convert(leading)
        transformed = prefix + line[len(leading):]
        if new_start + len(transformed) > 262144:raise ValueError('Шаблон с текущими отступами превышает 256k символов.')
        out.append(transformed)
        while cursor < len(boundaries) and boundaries[cursor] <= old_start + len(line):
            position = boundaries[cursor] - old_start
            offset = len(base + convert(leading[:position])) if position < len(leading) else len(prefix) + position - len(leading)
            mapped[boundaries[cursor]] = new_start + offset;cursor += 1
        old_start += len(line) + 1;new_start += len(transformed) + 1
    return RenderedSnippet('\n'.join(out), tuple((identity, mapped[a], mapped[b]) for identity, a, b in fields), mapped[final])


def _builtin(identity, title, body, defaults=(), *, minor=11, description=''):
    return validate_snippet({'id': identity, 'title': title, 'scope': 'python', 'description': description,
        'body': body, 'placeholders': [{'id': n, 'default': text} for n, text in defaults],
        'min_python': [3, minor], 'source': 'built-in'})


@lru_cache(maxsize=1)
def _catalog():
    # Created on first use, never imported by entry point or the Shell.
    return [
        _builtin('if', 'if · условие', 'if ${1}:\n\t${2}', [(1, 'condition'), (2, 'pass')]),
        _builtin('elif', 'elif · дополнительное условие', 'elif ${1}:\n\t${2}', [(1, 'condition'), (2, 'pass')]),
        _builtin('else', 'else · иначе', 'else:\n\t${1}', [(1, 'pass')]),
        _builtin('for', 'for · цикл', 'for ${1} in ${2}:\n\t${3}', [(1, 'item'), (2, 'items'), (3, 'pass')]),
        _builtin('while', 'while · цикл по условию', 'while ${1}:\n\t${2}', [(1, 'condition'), (2, 'pass')]),
        _builtin('def', 'def · функция', 'def ${1}(${2}):\n\t${3}', [(1, 'function'), (2, 'args'), (3, 'pass')]),
        _builtin('async-def', 'async def · асинхронная функция', 'async def ${1}(${2}):\n\t${3}', [(1, 'function'), (2, 'args'), (3, 'pass')]),
        _builtin('class', 'class · класс', 'class ${1}:\n\tdef __init__(self${2}):\n\t\t${3}', [(1, 'MyClass'), (2, ''), (3, 'pass')]),
        _builtin('try', 'try / except / finally', 'try:\n\t${1}\nexcept ${2} as ${3}:\n\t${4}\nfinally:\n\t${5}', [(1, 'pass'), (2, 'Exception'), (3, 'error'), (4, 'raise'), (5, 'pass')]),
        _builtin('with', 'with · контекстный менеджер', 'with ${1} as ${2}:\n\t${3}', [(1, 'open("file.txt", encoding="utf-8")'), (2, 'file'), (3, 'pass')]),
        _builtin('match', 'match / case · сопоставление', 'match ${1}:\n\tcase ${2}:\n\t\t${3}\n\tcase _:\n\t\t${4}', [(1, 'value'), (2, '0'), (3, 'pass'), (4, 'pass')], minor=10),
        _builtin('main', 'main · точка входа', 'def ${1}():\n\t${2}\n\n\nif __name__ == "__main__":\n\t${1}()', [(1, 'main'), (2, 'pass')]),
        _builtin('list-comprehension', 'List comprehension', '[${1} for ${1} in ${2}]', [(1, 'item'), (2, 'items')]),
        _builtin('dict-comprehension', 'Dict comprehension', '{${1}: ${2} for ${1}, ${2} in ${3}}', [(1, 'key'), (2, 'value'), (3, 'pairs')]),
        _builtin('unittest', 'unittest.TestCase', 'import unittest\n\n\nclass ${1}(unittest.TestCase):\n\tdef test_${2}(self):\n\t\tself.assertEqual(${3}, ${4})', [(1, 'ExampleTests'), (2, 'example'), (3, '1 + 1'), (4, '2')]),
        _builtin('function', 'Функция с docstring', 'def ${1}(${2}):\n\t"""${3}"""\n\treturn ${4}', [(1, 'calculate'), (2, 'value'), (3, 'Описание функции.'), (4, 'value')]),
        _builtin('docstring', 'Docstring', '"""${1}"""', [(1, 'Описание.')]),
    ]


def builtins():return copy.deepcopy(_catalog())


def decode_json(raw):
    try:return decode_data(raw, LIMITS)
    except ProtocolError as exc:
        reason={'TOO_LARGE':'JSON шаблонов превышает допустимый размер (файл до 1 МиБ).',
                'TOO_DEEP':'Слишком глубокая вложенность JSON шаблонов.',
                'DUPLICATE_KEY':'В JSON повторяется имя поля.',
                'INVALID_NUMBER':'JSON содержит недопустимое число.',
                'TOO_MANY_ITEMS':'В JSON слишком много элементов.'}.get(exc.code,'Некорректный JSON шаблонов: требуется UTF-8 и обычные JSON-данные.')
        raise ValueError(reason) from exc


def decode_bundle(raw):
    value = decode_json(raw)
    if type(value) is not dict or set(value) != {'version', 'snippets'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Ожидается JSON snippets версии 1.')
    items = value['snippets']
    if type(items) is not list or len(items) > MAX_SNIPPETS:raise ValueError('Не более 256 пользовательских шаблонов.')
    result = [validate_snippet(item, user_only=True) for item in items]
    reserved = {item['id'] for item in builtins()};seen = set()
    for item in result:
        if item['id'] in reserved or item['id'] in seen:raise ValueError('Повторный или встроенный ID шаблона: ' + item['id'])
        seen.add(item['id'])
    return result


def encode_bundle(items):
    validate_data(items, LIMITS)
    raw = json.dumps({'version': 1, 'snippets': items}, ensure_ascii=False, indent=2).encode('utf-8')
    decode_bundle(raw)
    return raw


class SnippetStore:
    def __init__(self, directory):
        self.path = Path(directory) / 'snippets-v1.json'
        self.users = [];self.error = '';self.fingerprint = None
        try:
            with self.path.open('rb') as stream:raw = stream.read(MAX_BYTES + 1)
            self.fingerprint = hashlib.sha256(raw).hexdigest()
            self.users = decode_bundle(raw)
        except FileNotFoundError:pass
        except (OSError, ValueError) as exc:self.error = 'Не удалось прочитать пользовательские шаблоны: ' + str(exc)

    def all(self):return builtins() + copy.deepcopy(self.users)

    def replace(self, items):
        raw = encode_bundle(items)
        if self.error:raise ValueError('Повреждённый файл сохранён без изменений. Сначала восстанови файл шаблонов через библиотеку.')
        if self.path.is_symlink():raise ValueError('Файл шаблонов профиля не должен быть символической ссылкой.')
        self._check_unchanged()
        from .storage import atomic_write
        atomic_write(self.path, raw)
        self.users = decode_bundle(raw);self.error = '';self.fingerprint = hashlib.sha256(raw).hexdigest()

    def _check_unchanged(self):
        try:
            with self.path.open('rb') as stream:current = hashlib.sha256(stream.read(MAX_BYTES + 1)).hexdigest()
        except FileNotFoundError:current = None
        if current != self.fingerprint:raise ValueError('Файл шаблонов изменён другой программой. Нажми «Перечитать файл» в библиотеке шаблонов.')

    def reload(self):
        refreshed = SnippetStore(self.path.parent)
        self.users, self.error, self.fingerprint = refreshed.users, refreshed.error, refreshed.fingerprint

    def recover(self):
        """Explicit recovery preserves the original file by a same-folder rename."""
        if not self.error:raise ValueError('Файл шаблонов не требует восстановления.')
        if self.path.is_symlink():raise ValueError('Символическая ссылка не будет перемещена или перезаписана.')
        self._check_unchanged()
        backup = self.path.with_name('snippets-v1.invalid-' + uuid.uuid4().hex + '.json')
        if backup.exists():raise FileExistsError('Путь резервной копии занят.')
        self.path.rename(backup)
        from .storage import atomic_write
        raw = encode_bundle([])
        try:atomic_write(self.path, raw)
        except OSError:
            if not self.path.exists():backup.rename(self.path)
            raise
        self.users = [];self.error = '';self.fingerprint = hashlib.sha256(raw).hexdigest()
        return backup

    def upsert(self, value):
        value = validate_snippet(value, user_only=True)
        items = [item for item in self.users if item['id'] != value['id']] + [value]
        self.replace(items)

    def delete(self, identity):
        if any(item['id'] == identity for item in builtins()):raise ValueError('Встроенные шаблоны неизменяемы.')
        self.replace([item for item in self.users if item['id'] != identity])

    def import_file(self, path):
        with Path(path).open('rb') as stream:incoming = decode_bundle(stream.read(MAX_BYTES + 1))
        conflicts = {item['id'] for item in incoming} & {item['id'] for item in self.users}
        if conflicts:raise ValueError('Импорт содержит существующие ID. Измени ID или удали старый шаблон явно: ' + ', '.join(sorted(conflicts)[:5]))
        self.replace(self.users + incoming)

    def export_file(self, path):
        target = Path(path)
        if target.resolve() == self.path.resolve():raise ValueError('Для экспорта выбери отдельный файл, не рабочий файл профиля.')
        from .storage import atomic_write
        atomic_write(target, encode_bundle(self.users))
