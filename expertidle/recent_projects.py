"""Bounded project history. Paths are data: no filesystem access or project imports."""
from __future__ import annotations

import os
import time

LIMIT = 12


def path_key(path):
    return os.path.normcase(os.path.abspath(os.path.expanduser(path)))


def normalize(entries, *, legacy=''):
    result = []
    seen = set()
    for value in entries[:100] if type(entries) is list else []:
        if type(value) is not dict:continue
        path = value.get('path')
        opened = value.get('opened', 0)
        if type(path) is not str or not path or len(path) > 4096 or '\0' in path:continue
        if type(opened) not in (int, float) or not 0 <= opened <= 1e12:opened = 0
        key = path_key(path)
        if key in seen:continue
        seen.add(key)
        result.append({'path': path, 'opened': opened, 'pinned': value.get('pinned') is True})
    if not result and type(legacy) is str and legacy and len(legacy) <= 4096 and '\0' not in legacy:
        result.append({'path': legacy, 'opened': 0, 'pinned': False})
    return sorted(result, key=lambda item: (item['pinned'], item['opened']), reverse=True)[:LIMIT]


def record(entries, path, *, now=None):
    path = os.fspath(path)
    if type(path) is not str or not path or len(path) > 4096 or '\0' in path:raise ValueError('Invalid project path.')
    result = normalize(entries)
    key = path_key(path)
    previous = next((item for item in result if path_key(item['path']) == key), None)
    result = [item for item in result if path_key(item['path']) != key]
    if len(result) == LIMIT:
        victim = next((item for item in reversed(result) if not item['pinned']), result[-1])
        result.remove(victim)
    result.append({'path': path, 'opened': time.time() if now is None else now,
                   'pinned': previous['pinned'] if previous else False})
    return normalize(result)


def pin(entries, path, pinned):
    key = path_key(path)
    return normalize([dict(item, pinned=bool(pinned)) if path_key(item['path']) == key else item
                      for item in normalize(entries)])


def remove(entries, path):
    key = path_key(path)
    return [item for item in normalize(entries) if path_key(item['path']) != key]
