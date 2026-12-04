"""A finite placeholder session. No timers or objects exist until insertion."""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QTextEdit

from .theme_runtime import theme_rgba


class SnippetSession(QObject):
    def __init__(self, editor, fields, final):
        super().__init__(editor)
        self.editor = editor;self.fields = [list(field) for field in fields];self.final = final
        self.order = sorted({field[0] for field in fields});self.active = 0
        self.applying = False;self.selecting = False;self.finished = False
        self.timer = QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.flush)
        editor.document().contentsChange.connect(self.changed)
        editor.cursorPositionChanged.connect(self.cursor_changed)

    def select(self, identity):
        self.active = next(i for i, field in enumerate(self.fields) if field[0] == identity)
        _, start, end = self.fields[self.active]
        cursor = QTextCursor(self.editor.document());cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.selecting = True
        try:self.editor.setTextCursor(cursor)
        finally:self.selecting = False
        self.editor.update_selections()

    def start(self):
        if self.order:self.select(self.order[0])
        else:self.finish(move_final=True)

    def _shift(self, position, removed, added, edited):
        delta = added - removed
        for index, field in enumerate(self.fields):
            if index == edited:field[2] += delta
            elif field[1] >= position + removed:field[1] += delta;field[2] += delta
            elif field[2] > position:raise ValueError('Edit crosses snippet fields.')
        if self.final >= position + removed:self.final += delta
        elif self.final >= position:self.final = position + added

    def changed(self, position, removed, added):
        if self.finished or self.applying or not (removed or added):return
        candidates = [i for i, (_, start, end) in enumerate(self.fields)
                      if start <= position and position + removed <= end]
        if not candidates:self.finish(sync=False);return
        self.active = self.active if self.active in candidates else candidates[0]
        try:self._shift(position, removed, added, self.active)
        except ValueError:self.finish(sync=False);return
        self.timer.start(0)

    def cursor_changed(self):
        if self.finished or self.applying or self.selecting:return
        cursor = self.editor.textCursor()
        inside = [i for i, (_, start, end) in enumerate(self.fields)
                  if start <= cursor.selectionStart() and cursor.selectionEnd() <= end]
        if self.active in inside:return
        if inside:self.active = inside[0]
        else:self.finish()

    def flush(self):
        self.timer.stop()
        if self.finished:return
        identity, start, end = self.fields[self.active]
        cursor = QTextCursor(self.editor.document());cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        text = cursor.selectedText().replace('\u2029', '\n')
        mirrors = [i for i, field in enumerate(self.fields) if field[0] == identity and i != self.active]
        if not mirrors:return
        from ..syntax import qt_offset
        width=qt_offset(text,len(text))
        self.applying = True
        edit = QTextCursor(self.editor.document());edit.joinPreviousEditBlock()
        try:
            for index in sorted(mirrors, key=lambda i: self.fields[i][1], reverse=True):
                _, a, b = self.fields[index]
                edit.setPosition(a);edit.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
                if edit.selectedText().replace('\u2029', '\n') == text:continue
                self._shift(a, b - a, width, index)
                edit.insertText(text)
        finally:
            edit.endEditBlock();self.applying = False
        self.editor.update_selections()

    def move(self, backwards=False):
        self.flush()
        if self.finished:return
        identity = self.fields[self.active][0];index = self.order.index(identity)
        target = index - 1 if backwards else index + 1
        if target < 0:self.select(self.order[0])
        elif target >= len(self.order):self.finish(move_final=True)
        else:self.select(self.order[target])

    def selections(self):
        if self.finished:return []
        result = []
        for _, start, end in self.fields:
            if start == end:continue
            selection = QTextEdit.ExtraSelection();selection.cursor = QTextCursor(self.editor.document())
            selection.cursor.setPosition(start);selection.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection.format.setBackground(theme_rgba('base.violet', 38));result.append(selection)
        return result

    def finish(self, *, move_final=False, sync=True):
        if self.finished:return
        if sync and self.timer.isActive():self.flush()
        self.finished = True;self.timer.stop()
        self.editor.document().contentsChange.disconnect(self.changed)
        self.editor.cursorPositionChanged.disconnect(self.cursor_changed)
        if self.editor.snippet_session is self:self.editor.snippet_session = None
        if move_final:
            cursor = self.editor.textCursor();cursor.setPosition(min(self.final, self.editor.document().characterCount() - 1))
            self.editor.setTextCursor(cursor)
        self.editor.update_selections();self.deleteLater()
