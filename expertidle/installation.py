"""Read-only discovery of per-user installations and safe update planning.

Registration is a hint, never proof that an arbitrary directory belongs to us.
No profile or project is modified by discovery. Previews use SemVer ordering.
"""
from __future__ import annotations
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from .distribution import PRODUCT, MARKER, load_state, safe_relative
from .storage import atomic_write

VERSION = re.compile(r'^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$')


def compare_versions(left: str, right: str) -> int:
    def parse(value):
        match = VERSION.fullmatch(value)
        if not match:
            raise ValueError('Некорректная версия: ' + str(value))
        return tuple(map(int, match.group(1, 2, 3))), match.group(4)
    a, ap = parse(left); b, bp = parse(right)
    if a != b:
        return (a > b) - (a < b)
    if ap is None or bp is None:
        return 0 if ap == bp else 1 if ap is None else -1
    ax, bx = ap.split('.'), bp.split('.')
    for x, y in zip(ax, bx):
        if x == y:
            continue
        if x.isdecimal() and y.isdecimal():
            return (int(x) > int(y)) - (int(x) < int(y))
        if x.isdecimal() != y.isdecimal():
            return -1 if x.isdecimal() else 1
        return (x > y) - (x < y)
    return (len(ax) > len(bx)) - (len(ax) < len(bx))


@dataclass(frozen=True)
class Installation:
    root: Path
    state: dict
    source: str = ''

    @property
    def version(self) -> str:
        return self.state['version']

    @property
    def incomplete(self) -> bool:
        return self.state.get('incomplete') is True


def inspect_installation(root: Path, source: str = '') -> Installation:
    root = Path(root).resolve(strict=True)
    marker = json.loads((root / MARKER).read_text(encoding='utf-8-sig'))
    if marker.get('product') != PRODUCT or marker.get('schema') != 1:
        raise ValueError('Папка не является установкой ExpertIDLE')
    state = load_state(root)
    if state is None:
        # Our valid marker exists, but a cancelled/failed first install has never
        # committed current.json. Discover it as recoverable, not as a second app.
        return Installation(root, {'version':'0.0.0', 'incomplete':True}, source)
    if not state or state.get('schema') != 1:
        raise ValueError('Повреждён файл состояния установленного ExpertIDLE')
    compare_versions(state['version'], state['version'])
    for key, prefix in (('release', 'versions'), ('runtime', 'runtimes')):
        relative = safe_relative(state[key])
        if len(relative.parts) != 2 or relative.parts[0] != prefix:
            raise ValueError('Неверный путь ' + key)
        if not (root / str(relative)).resolve().is_relative_to(root):
            raise ValueError('Путь выходит из каталога установки')
    # Missing runtime can be repaired; never mistake it for a fresh installation.
    return Installation(root, state, source)


def discover_installations(candidates) -> tuple[list[Installation], list[dict]]:
    found, invalid, seen = [], [], set()
    for source, value in candidates:
        if not value:
            continue
        root = Path(value)
        key = os.path.normcase(str(root.resolve())).casefold()
        if key in seen:
            continue
        seen.add(key)
        if not root.exists():
            continue
        try:
            found.append(inspect_installation(root, source))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # A stale registration must not cause silent installation to another path.
            invalid.append({'source': source, 'path': str(root), 'error': str(exc)})
    return found, invalid


def update_mode(current: str | None, incoming: str) -> str:
    if current is None:
        compare_versions(incoming, incoming)
        return 'install'
    order = compare_versions(incoming, current)
    if order < 0:
        raise ValueError('Установлена более новая версия. Для возврата используйте «Откатить обновление».')
    return 'repair' if order == 0 else 'update'


def write_location(profile: Path, root: Path, version: str) -> None:
    """A discovery hint; not the authoritative current.json activation pointer."""
    atomic_write(Path(profile) / 'installation.json', json.dumps({
        'schema': 1, 'product': PRODUCT, 'root': str(Path(root).resolve()),
        'version': version,
    }, ensure_ascii=False, indent=2).encode('utf-8'))
