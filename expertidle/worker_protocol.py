"""Bounded UTF-8 JSON frames for dedicated worker control channels.

No application/Qt imports. User stdout/stderr must NEVER enter this channel.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import struct
import uuid

PROTOCOL = 'eid-work-1'
STATUSES = ('started', 'progress', 'partial', 'completed', 'failed', 'cancelled')
BASE_FIELDS = frozenset(('protocol', 'request_id', 'session_id', 'kind',
                         'project_id', 'document_id', 'revision', 'payload'))
OPTIONAL_FIELDS = frozenset(('run_id', 'interpreter', 'status', 'error'))
KIND = re.compile(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+')


class ProtocolError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class ProtocolLimits:
    max_frame_bytes: int = 1024 * 1024
    max_depth: int = 16
    max_nodes: int = 32768
    max_string_bytes: int = 1024 * 1024

    def __post_init__(self):
        for name, low, high in (('max_frame_bytes', 256, 8 * 1024 * 1024),
                                ('max_depth', 2, 32), ('max_nodes', 16, 100000),
                                ('max_string_bytes', 64, 8 * 1024 * 1024)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError('Invalid protocol limit: ' + name)


DEFAULT_LIMITS = ProtocolLimits()


def _text(value, maximum, field, *, nullable=False):
    if nullable and value is None:return
    if type(value) is not str or not 1 <= len(value) <= maximum or '\0' in value:
        raise ProtocolError('INVALID_SCHEMA', 'Invalid worker field: ' + field)


def _identifier(value, field, *, nullable=False):
    if nullable and value is None:return
    _text(value, 64, field)
    try:uuid.UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ProtocolError('INVALID_SCHEMA', 'Invalid worker identifier: ' + field) from exc


def validate_data(value, limits=DEFAULT_LIMITS):
    """Check exact JSON builtins without user equality, iteration or repr calls."""
    pending = [(value, 0)]
    nodes = 0
    minimum_bytes = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if nodes > limits.max_nodes:
            raise ProtocolError('TOO_MANY_ITEMS', 'Worker payload has too many values.')
        kind = type(item)
        if kind is dict or kind is list:
            if depth >= limits.max_depth:
                raise ProtocolError('TOO_DEEP', 'Worker payload nesting limit exceeded.')
            if len(item) > limits.max_nodes - nodes:
                raise ProtocolError('TOO_MANY_ITEMS', 'Worker payload has too many values.')
            children = len(item) * (2 if kind is dict else 1)
            if nodes + len(pending) + children > limits.max_nodes:
                raise ProtocolError('TOO_MANY_ITEMS', 'Worker payload has too many values.')
            minimum_bytes += 2 + max(0, len(item) - 1)
            if kind is dict:
                for key, child in item.items():
                    if type(key) is not str:
                        raise ProtocolError('INVALID_JSON_TYPE', 'Worker object keys must be strings.')
                    pending.append((key, depth + 1))
                    pending.append((child, depth + 1))
            else:pending.extend((child, depth + 1) for child in item)
        elif kind is str:
            try:size = len(item.encode('utf-8'))
            except UnicodeError as exc:
                raise ProtocolError('INVALID_UTF8', 'Worker strings must contain valid Unicode.') from exc
            if size > limits.max_string_bytes:
                raise ProtocolError('TOO_LARGE', 'Worker string limit exceeded.')
            minimum_bytes += size + 2
        elif kind is int:
            if item.bit_length() > 64:
                raise ProtocolError('INVALID_NUMBER', 'Worker integers must fit within 64 bits.')
            minimum_bytes += len(str(item))
        elif kind is float:
            if not math.isfinite(item):
                raise ProtocolError('INVALID_NUMBER', 'Worker numbers must be finite.')
            minimum_bytes += len(str(item))
        elif item is not None and kind is not bool:
            raise ProtocolError('INVALID_JSON_TYPE', 'Only exact JSON builtins are accepted.')
        else:minimum_bytes += 4
        if minimum_bytes > limits.max_frame_bytes:
            raise ProtocolError('TOO_LARGE', 'Worker payload exceeds the configured frame size.')


def validate_message(message, limits=DEFAULT_LIMITS):
    validate_data(message, limits)
    if type(message) is not dict or not BASE_FIELDS <= message.keys():
        raise ProtocolError('INVALID_SCHEMA', 'Incomplete worker message.')
    if message.keys() - BASE_FIELDS - OPTIONAL_FIELDS:
        raise ProtocolError('INVALID_SCHEMA', 'Unknown worker message fields.')
    if message['protocol'] != PROTOCOL:
        raise ProtocolError('UNSUPPORTED_PROTOCOL', 'Unsupported worker protocol version.')
    _identifier(message['request_id'], 'request_id')
    _identifier(message['session_id'], 'session_id')
    _identifier(message.get('run_id'), 'run_id', nullable=True)
    _identifier(message['document_id'], 'document_id', nullable=True)
    _text(message['project_id'], 4096, 'project_id')
    _text(message['kind'], 80, 'kind')
    if not KIND.fullmatch(message['kind']):
        raise ProtocolError('INVALID_SCHEMA', 'Invalid worker operation name.')
    revision = message['revision']
    if type(revision) is not int or not 0 <= revision <= 2**63 - 1:
        raise ProtocolError('INVALID_SCHEMA', 'Invalid source revision.')
    if type(message['payload']) is not dict:
        raise ProtocolError('INVALID_SCHEMA', 'Worker payload must be an object.')
    if 'interpreter' in message:
        _text(message['interpreter'], 32768, 'interpreter', nullable=True)
    if 'status' in message and message['status'] not in STATUSES:
        raise ProtocolError('INVALID_SCHEMA', 'Unknown worker status.')
    error = message.get('error')
    if message.get('status') == 'failed':
        if type(error) is not dict or set(error) != {'code', 'message'}:
            raise ProtocolError('INVALID_SCHEMA', 'Failed worker result requires a typed error.')
        _text(error['code'], 64, 'error.code')
        _text(error['message'], 1000, 'error.message')
    elif error is not None:
        raise ProtocolError('INVALID_SCHEMA', 'Unexpected worker error field.')
    return message


def _check_json_depth(raw, maximum):
    # Check BEFORE json.loads: a small deeply nested frame must not consume the
    # parser's recursion stack. Structural bytes inside strings are ignored.
    depth = 0
    quoted = escaped = False
    for char in raw:
        if quoted:
            if escaped:escaped = False
            elif char == 92:escaped = True
            elif char == 34:quoted = False
        elif char == 34:quoted = True
        elif char == 91 or char == 123:
            depth += 1
            if depth > maximum:
                raise ProtocolError('TOO_DEEP', 'Worker JSON nesting limit exceeded.')
        elif char == 93 or char == 125:depth -= 1


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ProtocolError('DUPLICATE_KEY', 'Duplicate worker JSON object key.')
        result[key] = value
    return result


def _constant(value):
    raise ProtocolError('INVALID_NUMBER', 'Non-finite worker JSON number.')


def _decode_json(raw, limits):
    if type(raw) is not bytes or not 1 <= len(raw) <= limits.max_frame_bytes:
        raise ProtocolError('TOO_LARGE', 'Invalid worker frame size.')
    _check_json_depth(raw, limits.max_depth)
    try:
        text = raw.decode('utf-8', errors='strict')
        message = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except ProtocolError:raise
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError('INVALID_JSON', 'Malformed UTF-8 worker JSON.') from exc
    return message


def decode_data(raw, limits=DEFAULT_LIMITS):
    """Bounded plain JSON for local data formats, with the same safe parser."""
    value = _decode_json(raw, limits)
    validate_data(value, limits)
    return value


def decode_message(raw, limits=DEFAULT_LIMITS):
    return validate_message(_decode_json(raw, limits), limits)


def encode_message(message, limits=DEFAULT_LIMITS):
    validate_message(message, limits)
    raw = json.dumps(message, ensure_ascii=False, allow_nan=False,
                     separators=(',', ':')).encode('utf-8')
    if len(raw) > limits.max_frame_bytes:
        raise ProtocolError('TOO_LARGE', 'Worker frame exceeds the configured limit.')
    return struct.pack('!I', len(raw)) + raw


def _read_exact(stream, size, *, allow_eof=False):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            if not data and allow_eof:return None
            raise ProtocolError('TRUNCATED_FRAME', 'Worker channel ended in a partial frame.')
        data.extend(chunk)
    return bytes(data)


def read_message(stream, limits=DEFAULT_LIMITS):
    header = _read_exact(stream, 4, allow_eof=True)
    if header is None:return None
    size = struct.unpack('!I', header)[0]
    if not 1 <= size <= limits.max_frame_bytes:
        raise ProtocolError('TOO_LARGE', 'Worker frame rejected before allocation.')
    return decode_message(_read_exact(stream, size), limits)


def write_message(stream, message, limits=DEFAULT_LIMITS):
    raw = memoryview(encode_message(message, limits))
    while raw:
        written = stream.write(raw)
        if type(written) is not int or not 0 < written <= len(raw):
            raise ProtocolError('CHANNEL_CLOSED', 'Worker control channel stopped accepting data.')
        raw = raw[written:]
    stream.flush()


def request(kind, *, session_id, project_id, payload=None, document_id=None,
            revision=0, run_id=None, interpreter=None):
    return validate_message({'protocol': PROTOCOL, 'request_id': uuid.uuid4().hex,
                             'session_id': session_id, 'project_id': project_id,
                             'kind': kind, 'document_id': document_id, 'revision': revision,
                             'run_id': run_id, 'interpreter': interpreter,
                             'payload': payload if payload is not None else {}})


def response(original, status, *, payload=None, error=None):
    validate_message(original)
    result = {key: value for key, value in original.items() if key not in ('payload', 'status', 'error')}
    result.update(status=status, payload=payload if payload is not None else {})
    if error is not None:result['error'] = error
    return validate_message(result)


def negotiate(protocols):
    if type(protocols) is not list or len(protocols) > 8 or any(type(p) is not str for p in protocols):
        raise ProtocolError('INVALID_SCHEMA', 'Invalid supported protocol list.')
    if PROTOCOL not in protocols:
        raise ProtocolError('UNSUPPORTED_PROTOCOL', 'No mutually supported worker protocol.')
    return PROTOCOL
