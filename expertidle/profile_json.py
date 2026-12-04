"""Bounded, no-follow JSON loading for persistent user-profile state."""
from __future__ import annotations

from dataclasses import dataclass
import errno
import json
import math
import os
from pathlib import Path
import stat
import uuid


@dataclass(frozen=True)
class JsonLimits:
    max_bytes: int
    max_depth: int
    max_nodes: int
    max_string_bytes: int
    max_number_chars: int = 128

    def __post_init__(self):
        for value in (self.max_bytes, self.max_depth, self.max_nodes,
                      self.max_string_bytes, self.max_number_chars):
            if type(value) is not int or value < 1:
                raise ValueError('JSON limits must be positive integers.')


def read_regular_file(path: Path, maximum: int) -> bytes:
    """Read at most ``maximum`` bytes from one no-follow regular-file handle."""
    path = Path(path)
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
             getattr(os, 'O_CLOEXEC', 0) | getattr(os, 'O_NONBLOCK', 0))
    nofollow = getattr(os, 'O_NOFOLLOW', 0)
    before = None
    observed = path.lstat()
    if not stat.S_ISREG(observed.st_mode):
        raise ValueError('Profile JSON must be a regular file.')
    if nofollow:
        flags |= nofollow
    else:
        # Windows has no O_NOFOLLOW. Comparing lstat with the opened handle
        # rejects links and a replacement between inspection and os.open().
        before = observed
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('Profile JSON links are not allowed.') from None
        raise
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError('Profile JSON must be a regular file.')
        if before is not None and not os.path.samestat(before, opened):
            raise ValueError('Profile JSON changed while it was opened.')
        if opened.st_size > maximum:
            raise ValueError('Profile JSON exceeds its byte limit.')
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = -1
            try: raw = stream.read(maximum + 1)
            except MemoryError as exc: raise ValueError('Profile JSON could not be read within memory limits.') from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(raw) > maximum:
        raise ValueError('Profile JSON exceeds its byte limit.')
    return raw


def _scan(raw: bytes, limits: JsonLimits) -> None:
    """Bound parser work before the recursive standard-library decoder runs."""
    depth = nodes = 0
    stack: list[int] = []
    index = 0
    size = len(raw)

    def node():
        nonlocal nodes
        nodes += 1
        if nodes > limits.max_nodes:
            raise ValueError('Profile JSON contains too many values.')

    while index < size:
        char = raw[index]
        if char in (9, 10, 13, 32, 44, 58):
            index += 1
            continue
        if char in (91, 123):  # [ {
            node()
            stack.append(char)
            depth += 1
            if depth > limits.max_depth:
                raise ValueError('Profile JSON nesting is too deep.')
            index += 1
            continue
        if char in (93, 125):  # ] }
            if not stack or (char == 93) != (stack[-1] == 91):
                raise ValueError('Malformed profile JSON structure.')
            stack.pop()
            depth -= 1
            index += 1
            continue
        if char == 34:  # JSON string; count keys too, since they also allocate.
            node()
            start = index
            index += 1
            escaped = False
            while index < size:
                current = raw[index]
                if current < 32:
                    raise ValueError('Profile JSON contains a control character.')
                if escaped:
                    escaped = False
                elif current == 92:
                    escaped = True
                elif current == 34:
                    break
                index += 1
                if index - start - 1 > limits.max_string_bytes:
                    raise ValueError('Profile JSON string exceeds its limit.')
            if index >= size:
                raise ValueError('Profile JSON contains an unterminated string.')
            if index - start - 1 > limits.max_string_bytes:
                raise ValueError('Profile JSON string exceeds its limit.')
            index += 1
            continue
        if char == 45 or 48 <= char <= 57:  # - or digit
            node()
            start = index
            index += 1
            while index < size and raw[index] in b'0123456789+-.eE':
                index += 1
            if index - start > limits.max_number_chars:
                raise ValueError('Profile JSON number exceeds its limit.')
            continue
        if 65 <= char <= 90 or 97 <= char <= 122:
            node()
            index += 1
            while index < size and (65 <= raw[index] <= 90 or 97 <= raw[index] <= 122):
                index += 1
            continue
        # The JSON decoder will report other malformed bytes. They cannot add
        # recursive structure or an unbounded token that escaped these limits.
        index += 1
    if stack:
        raise ValueError('Malformed profile JSON structure.')


def decode_json(raw: bytes, limits: JsonLimits):
    if type(raw) is not bytes or len(raw) > limits.max_bytes:
        raise ValueError('Profile JSON exceeds its byte limit.')
    _scan(raw, limits)

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Profile JSON contains a duplicate key.')
            result[key] = value
        return result

    def integer(value):
        if len(value) > limits.max_number_chars:
            raise ValueError('Profile JSON number exceeds its limit.')
        return int(value)

    def floating(value):
        if len(value) > limits.max_number_chars:
            raise ValueError('Profile JSON number exceeds its limit.')
        result = float(value)
        if not math.isfinite(result):
            raise ValueError('Profile JSON numbers must be finite.')
        return result

    def constant(value):
        raise ValueError('Profile JSON numbers must be finite.')

    try:
        result = json.loads(raw.decode('utf-8', errors='strict'), object_pairs_hook=pairs,
                            parse_int=integer, parse_float=floating,
                            parse_constant=constant)
    except (UnicodeError, RecursionError, MemoryError, OverflowError, json.JSONDecodeError) as exc:
        raise ValueError('Malformed profile JSON.') from exc
    pending = [result]
    while pending:
        value = pending.pop()
        if type(value) is dict:
            pending.extend(value.keys());pending.extend(value.values())
        elif type(value) is list:
            pending.extend(value)
        elif type(value) is str:
            try: encoded = value.encode('utf-8')
            except UnicodeError as exc: raise ValueError('Malformed profile JSON.') from exc
            if len(encoded) > limits.max_string_bytes:
                raise ValueError('Profile JSON string exceeds its limit.')
    return result


def load_json(path: Path, limits: JsonLimits):
    return decode_json(read_regular_file(path, limits.max_bytes), limits)


def quarantine(path: Path) -> Path:
    """Move an invalid profile entry aside without following a symbolic link."""
    path = Path(path)
    info = path.lstat()
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
        raise ValueError('Only a regular file or link can be quarantined.')
    backup = path.with_name(f'{path.stem}.invalid-{uuid.uuid4().hex}{path.suffix}')
    path.rename(backup)
    return backup
