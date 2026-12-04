"""Read-only, bounded Git history. No checkout, hooks, network or textconv."""
from __future__ import annotations
import re


def parse_history(raw: bytes) -> list[dict]:
    fields = raw.decode('utf-8', 'replace').split('\0')
    result = []
    for i in range(0, len(fields)-3, 4):
        oid, author, date, subject = fields[i:i+4]
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', oid):
            raise ValueError('Неожиданный формат журнала Git.')
        result.append({'oid': oid, 'author': author, 'date': date, 'subject': subject})
    return result


def history(command, root, offset=0, path=None):
    offset = max(0, min(5000, int(offset))); limit = min(60, 5000-offset)
    if limit == 0:return {'items': [], 'more': False, 'offset': offset, 'root': root}
    # Unborn branches contain no commits, but are still valid repositories.
    try: command(root, 'rev-parse', '--verify', 'HEAD')
    except RuntimeError: return {'items': [], 'more': False, 'offset': offset, 'root': root}
    args = ['log', '--no-color', '--no-decorate', '-z', '--format=%H%x00%an%x00%aI%x00%s', f'--max-count={limit+1}', f'--skip={offset}', '--']
    if path: args.append(path)
    items = parse_history(command(root, *args))
    return {'items': items[:limit], 'more': len(items)>limit and offset+limit < 5000, 'offset': offset, 'root': root}


def commit(command, root, oid):
    if not isinstance(oid, str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', oid):
        raise ValueError('Некорректный идентификатор коммита.')
    text = command(root, 'show', '--no-ext-diff', '--no-textconv', '--no-color', '--format=fuller', '--stat', '--patch', '--max-count=1', oid, '--')
    return {'text': text.decode('utf-8', 'replace'), 'oid': oid, 'root': root}
