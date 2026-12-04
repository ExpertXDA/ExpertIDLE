"""Ctrl-click/F12 navigation with bounded history and stale-result rejection."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QTextCursor
from shiboken6 import isValid
from ..syntax import qt_offset
from ..navigation import source_hash


@dataclass
class Location:
    identity: str
    path: str | None
    cursor: QTextCursor
    line: int
    column: int
    def key(self): return self.identity, self.line, self.column


class CodeNavigation(QObject):
    def __init__(self, window):
        super().__init__(window); self.window = window
        self.pending = {}; self.last_request = 0; self.back = []; self.forward = []
        self.dialog = None
    def here(self, editor=None):
        e = editor or self.window.editor()
        if e is None: return None
        line, col = e.line_column()
        return Location(e.model.identity, str(e.model.file.path) if e.model.file.path else None,
                        QTextCursor(e.textCursor()), line, col)
    def request(self, editor, action='goto'):
        w = self.window
        if w._closing or editor not in w.editors(): return
        line, column = editor.line_column()
        # Only dirty imports require overlays. The source buffer itself is
        # always supplied, so local unsaved edits also navigate correctly.
        buffers = [{'path': str(e.model.file.path), 'source': e.toPlainText()}
                   for e in w.editors() if e.model.file.path and e.model.dirty]
        serial = w.analysis.request(action, editor.toPlainText(), editor=editor.model.identity,
                    revision=editor.revision, cursor=editor.textCursor().position(),
                    path=str(editor.model.file.path) if editor.model.file.path else None,
                    project=str(w.project), interpreter=w.interpreter,
                    line=line, column=column, buffers=buffers)
        self.pending = {serial: (self.here(editor), editor.revision, str(w.project))}
        self.last_request = serial
        w.statusBar().showMessage('Поиск определения…' if action == 'goto' else 'Поиск символов…', 2500)
    def receive(self, result):
        item = self.pending.pop(result.get('id'), None)
        if item is None or result.get('id') != self.last_request: return
        origin, revision, project = item; w = self.window
        e = w.editor()
        if (e is None or e.model.identity != origin.identity or e.revision != revision or
            e.textCursor().position() != result.get('cursor') or str(w.project) != project): return
        if result.get('error'):
            w.message('Навигация: ' + result['error'], notify=False); return
        candidates = result.get('items', [])
        if not candidates:
            w.message(result.get('message') or 'Определение не найдено.', notify=False); return
        if result['action'] == 'symbols':
            candidates = [dict(x, local=True, path=origin.path, source_hash=source_hash(e.toPlainText())) for x in candidates]
        if len(candidates) == 1 and result['action'] == 'goto': self.jump(candidates[0], origin)
        else:
            from .panes import Palette
            entries = []
            for target in candidates:
                title = target.get('qualified') or target['name']
                path = target.get('path')
                subtitle = (Path(path).name if path else 'Текущий буфер') + f":{target['line']}"
                if target.get('stub'): subtitle += ' · описание API (.pyi)'
                entries.append((title, subtitle, lambda t=target, o=origin: self.jump(t, o)))
            if self.dialog is not None and isValid(self.dialog): self.dialog.close()
            self.dialog = Palette(w, w.motion, 'Символы файла' if result['action'] == 'symbols' else 'Выберите определение', entries)
            self.dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.dialog.show()  # No nested event loop in the analysis result handler.
    def jump(self, target, origin):
        w = self.window
        active = w.editor()
        if active is None or active.model.identity != origin.identity: return False
        path = target.get('path')
        e = next((x for x in w.editors() if
                  (target.get('local') and x.model.identity == origin.identity) or
                  (path and x.model.file.path and x.model.file.path == Path(path).resolve())), None)
        if e is not None and target.get('source_hash') and source_hash(e.toPlainText()) != target['source_hash']:
            w.message('Исходный код изменился. Повторите переход к определению.', notify=False); return False
        if e is None:
            if not path or not Path(path).is_file():
                w.message('Файл определения больше не доступен.', notify=False); return False
            e = w.open_path(path)
        if e is None: return False
        if target.get('source_hash') and source_hash(e.toPlainText()) != target['source_hash']:
            w.tabs.setCurrentWidget(active);w.message('Файл определения изменился. Повторите переход.',notify=False);return False
        before = self.here(active)
        w.tabs.setCurrentWidget(e)
        e.go_to(target['line'], target.get('column', 0)); e.setFocus()
        after = self.here(e)
        if before.key() != after.key():
            if not self.back or self.back[-1].key() != before.key(): self.back.append(before)
            self.back = self.back[-100:]; self.forward.clear()
        if target.get('stub'):
            w.message('Открыто описание API (.pyi), а не реализация нативной функции.', notify=False)
        else: w.statusBar().showMessage('Определение: ' + target.get('qualified', target.get('name', '')), 3500)
        self.sync_actions(); return True
    def restore(self, where):
        w = self.window
        e = next((x for x in w.editors() if x.model.identity == where.identity), None)
        if e is None and where.path and Path(where.path).is_file(): e = w.open_path(where.path)
        if e is None: return False
        w.tabs.setCurrentWidget(e)
        # QTextCursor tracks inserted/deleted text while the document is open.
        try:
            if where.cursor.document() is e.document() and not where.cursor.isNull():
                e.setTextCursor(where.cursor); e.ensureCursorVisible()
            else: e.go_to(where.line, where.column)
        except RuntimeError: e.go_to(where.line, where.column)
        e.setFocus(); return True
    def travel(self, backwards=True):
        stack, other = (self.back, self.forward) if backwards else (self.forward, self.back)
        current = self.here()
        self.pending.clear()  # Pending requests cannot override explicit history.
        while stack:
            destination = stack.pop()
            if self.restore(destination):
                if current: other.append(current)
                del other[:-100]
                break
        self.sync_actions()
    def sync_actions(self):
        for key, stack in [('nav_back_action', self.back), ('nav_forward_action', self.forward)]:
            action = getattr(self.window, key, None)
            if action: action.setEnabled(bool(stack))
