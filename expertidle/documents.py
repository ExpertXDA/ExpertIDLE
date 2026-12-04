"""GUI-independent document, recovery and edit operations."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import copy
import os
import re
import time
import uuid
from .storage import MAX_FILE_BYTES, TextFile


@dataclass
class Document:
    file: TextFile = field(default_factory=TextFile)
    text: str = ''
    saved_text: str = ''
    identity: str = field(default_factory=lambda: uuid.uuid4().hex)
    title: str = 'Без имени'
    cursor: int = 0
    pinned: bool = False
    recovery_origin: str | None = None

    @property
    def dirty(self):
        return self.text != self.saved_text or bool(self.recovery_origin)

    @classmethod
    def load(cls, path):
        f, text = TextFile.load(Path(path))
        return cls(file=f, text=text, saved_text=text, title=f.path.name)

    def save(self, path=None, force=False):
        self.file.save(self.text, path, force=force)
        self.saved_text = self.text
        self.title = self.file.path.name
        self.recovery_origin = None

    def snapshot(self):
        return {'id': self.identity, 'path': str(self.file.path) if self.file.path else None,
                'text': self.text, 'saved_text': self.saved_text, 'title': self.title,
                'encoding': self.file.encoding, 'newline': self.file.newline,
                'fingerprint': self.file.fingerprint, 'cursor': self.cursor,
                'pinned': self.pinned, 'dirty': self.dirty, 'recovery_origin': self.recovery_origin}

    @classmethod
    def restore(cls, data, *, reopen=False, path_approved=False):
        supplied_path = data.get('path')
        path = Path(supplied_path).expanduser() if supplied_path and path_approved else None
        text = data['text']
        saved_text = data.get('saved_text', '')
        f = TextFile(path, data.get('encoding', 'utf-8'), data.get('newline', '\n'), data.get('fingerprint'))
        conflict = bool(supplied_path) and not path_approved
        if path is not None and path_approved:
            try:
                if reopen and not data.get('dirty') and text == saved_text:
                    # Clean tabs use the latest file contents, even after an external edit.
                    f, text = TextFile.load(path)
                    saved_text = text
                else:
                    conflict = path.stat().st_size > MAX_FILE_BYTES or f.changed_on_disk()
            except (OSError, ValueError, SyntaxError):
                conflict = True
        # A conflicting draft or an unreadable file survives as a separate buffer.
        origin = (str(path) if path is not None else supplied_path) if conflict else data.get('recovery_origin')
        title = data.get('title') or (Path(supplied_path).name if supplied_path else 'Без имени')
        if conflict:
            f = TextFile(encoding=data.get('encoding', 'utf-8'), newline=data.get('newline', '\n'))
            title += ' · восстановлено'
        return cls(file=f, text=text, saved_text=saved_text,
                   identity=data.get('id') or uuid.uuid4().hex, title=title,
                   cursor=max(0, min(len(text), int(data.get('cursor', 0)))),
                   pinned=bool(data.get('pinned')), recovery_origin=origin)


def selection_source(text: str, start_line: int = 1) -> str:
    import textwrap
    return '\n' * max(0, start_line - 1) + textwrap.dedent(text)


def indent_text(text: str, unindent=False, width=4) -> str:
    lines = text.split('\n')
    return '\n'.join((line[1:] if line.startswith('\t') else re.sub(r'^ {1,'+str(max(1,min(8,int(width))))+'}', '', line))
                     if unindent else (' '*max(1,min(8,int(width))) + line if line else line) for line in lines)


def comment_text(text: str) -> str:
    lines = text.split('\n')
    uncomment = all(not s.strip() or s.lstrip().startswith('#') for s in lines)
    if uncomment:
        return '\n'.join(re.sub(r'^(\s*)# ?', r'\1', s) for s in lines)
    indents = [len(s)-len(s.lstrip()) for s in lines if s.strip()]
    indent = min(indents, default=0)
    return '\n'.join(s[:indent]+'# '+s[indent:] if s.strip() else s for s in lines)


# Hard ceilings are checked before names are retained for bounded sorting.
_SCAN_DIRECTORY_ENTRY_LIMIT = 4096
_SCAN_NAME_BYTE_LIMIT = 2 * 1024 * 1024
_SCAN_DEPTH_LIMIT = 64
_SCAN_TIME_LIMIT = 5.0


def scan_project(root, maximum=3000, *, cancelled=None):
    root = Path(root)
    skip = {'.git','.hg','.svn','__pycache__','node_modules','.venv','venv','.idea','.mypy_cache','.ruff_cache'}
    extensions = {'.py','.pyw','.txt','.md','.json','.toml','.yaml','.yml','.ini','.cfg','.csv','.html','.css','.js','.xml','.sh','.bat','.cmd','.gitignore'}
    files=[];directories=[(root,0)];directory_count=0;name_bytes=0;limited=False
    deadline=time.monotonic()+_SCAN_TIME_LIMIT

    def stopped():
        return time.monotonic() >= deadline or (cancelled is not None and cancelled())

    while directories:
        if stopped() or directory_count >= maximum:return files,True
        directory,depth=directories.pop();child_names=[];file_names=[];entry_count=0;exhausted=False
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if stopped():exhausted=True;break
                    entry_count += 1;entry_name_bytes=len(os.fsencode(entry.name))
                    if entry_count > _SCAN_DIRECTORY_ENTRY_LIMIT or name_bytes+entry_name_bytes > _SCAN_NAME_BYTE_LIMIT:
                        exhausted=True;break
                    name_bytes += entry_name_bytes
                    try:
                        if entry.is_symlink():continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in skip:child_names.append(entry.name)
                        elif Path(entry.name).suffix.lower() in extensions or entry.name in {'.gitignore','Dockerfile','Makefile'}:
                            file_names.append(entry.name)
                    except OSError:continue
        except OSError:continue
        directory_count += 1
        for name in sorted(file_names):
            files.append(directory/name)
            if len(files) >= maximum:return files,True
        if exhausted:return files,True
        child_names.sort()
        if child_names and depth >= _SCAN_DEPTH_LIMIT:
            limited=True;continue
        queued=[]
        for name in child_names:
            if directory_count+len(directories)+len(queued) >= maximum:
                limited=True;break
            queued.append((directory/name,depth+1))
        directories.extend(reversed(queued))
    return files,limited
