"""Bounded, in-memory line markers relative to HEAD. Never writes a file."""
from __future__ import annotations
from difflib import SequenceMatcher


def line_markers(before: str, after: str, *, max_lines: int = 12000) -> dict[int, str]:
    if max(len(before),len(after))>1_000_000:
        raise ValueError('Маркеры Git отключены для файлов больше 1 МБ.')
    old=before.replace('\r\n','\n').replace('\r','\n').splitlines()
    new=after.replace('\r\n','\n').replace('\r','\n').splitlines()
    if max(len(old),len(new))>max_lines:
        raise ValueError('Превышен лимит строк для маркеров Git.')
    markers={}
    for tag,a,b,c,d in SequenceMatcher(None,old,new,autojunk=True).get_opcodes():
        if tag in ('insert','replace'):
            kind='added' if tag=='insert' else 'modified'
            for index in range(c,d):markers[index+1]=kind
        elif tag=='delete':markers[max(1,min(len(new),c+1))]='deleted'
    return markers
