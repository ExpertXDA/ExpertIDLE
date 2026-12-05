"""Incremental syntax color transition; never moves text or changes undo data.

Only changed, visible syntax spans are animated. Background analysis remains the
source of token ranges. Edits cancel a previous transition immediately. Large
buffers, hidden editors, rapid typing and reduced/economy modes use final colors.
"""
from __future__ import annotations
import time
from shiboken6 import isValid
from PySide6.QtCore import Property, QEvent, QSignalBlocker
from PySide6.QtGui import QColor, QTextBlockUserData, QTextCharFormat, QSyntaxHighlighter
from .theme_runtime import T
from .design import blend
from ..syntax import qt_offset


class BlockSyntax(QTextBlockUserData):
    def __init__(self, spans):
        super().__init__()
        self.spans = spans


class Highlighter(QSyntaxHighlighter):
    motion_effect = 'syntax_bloom'
    MAX_SOURCE = 120_000
    MAX_CHANGED_BLOCKS = 64
    MAX_VISIBLE_BLOCKS = 160

    def __init__(self, document, motion=None, owner=None):
        super().__init__(document)
        self.motion = motion
        self.owner = owner
        self.formats = {}
        self._bloom = 1.
        self._changed_spans = {}
        self._frames = 0
        self._editing = False
        self._last_edit = 0.
        self._rapid_until = 0.
        self.refresh_theme()
        if owner is not None:
            owner.installEventFilter(self)
            owner.verticalScrollBar().valueChanged.connect(self.finish_bloom)

    def allowed(self):
        m = self.motion
        return bool(m and m.enabled(self.motion_effect) and m.strength() > 0 and
                    not m.economy and not m.suspended and self.owner is not None
                    and self.owner.isVisible() and time.monotonic() >= self._rapid_until)

    def visible_numbers(self):
        if self.owner is None or not isValid(self.owner):
            return set()
        block = self.owner.firstVisibleBlock()
        result = set()
        height = self.owner.viewport().height()
        while block.isValid() and len(result) < self.MAX_VISIBLE_BLOCKS:
            rect = self.owner.blockBoundingGeometry(block).translated(self.owner.contentOffset())
            if rect.top() > height:
                break
            result.add(block.blockNumber())
            block = block.next()
        return result

    def refresh_theme(self):
        self.finish_bloom()
        self.formats = {}
        for name in ('comment', 'string', 'number', 'keyword', 'builtin', 'bracket'):
            fmt = QTextCharFormat(); fmt.setForeground(QColor(T('syntax.' + name)))
            if name == 'comment':
                fmt.setFontItalic(True)
            self.formats[name] = fmt
        self.rehighlight()

    def edited(self):
        """Called only for actual text edits, never formatting signals."""
        now = time.monotonic()
        if self._last_edit and now - self._last_edit < .09:
            self._rapid_until = now + .45
        self._last_edit = now
        self.finish_bloom()

    def set_spans(self, spans, source):
        if self.document().toPlainText() != source:
            return False
        self.finish_bloom()
        lines = source.split('\n'); updated = {}
        for sl, sc, el, ec, category in spans:
            if category not in self.formats or sl < 1:
                continue
            for line in range(sl, min(el, len(lines)) + 1):
                text = lines[line - 1]
                start = max(0, min(len(text), sc if line == sl else 0))
                end = max(start, min(len(text), ec if line == el else len(text)))
                entry = (qt_offset(text, start), qt_offset(text, end) - qt_offset(text, start), category)
                updated.setdefault(line - 1, []).append(entry)
        changed = []
        visible = self.visible_numbers() if self.allowed() and len(source) <= self.MAX_SOURCE else set()
        block = self.document().begin()
        while block.isValid():
            number = block.blockNumber()
            data = block.userData()
            before = data.spans if data is not None else ()
            after = tuple(updated.get(number, ()))
            if before != after:
                # Qt moves block data with the text when preceding lines change.
                block.setUserData(BlockSyntax(after) if after else None)
                changed.append(block)
                if number in visible:
                    added = set(after).difference(before)
                    if added:
                        self._changed_spans[number] = added
            block = block.next()
        if len(changed) > self.MAX_CHANGED_BLOCKS:
            self._changed_spans = {}
        self._bloom = 0. if self._changed_spans else 1.
        if len(changed) > self.MAX_CHANGED_BLOCKS:
            self.rehighlight()
        else:
            for block in changed:
                self.rehighlightBlock(block)
        if self._changed_spans:
            self.motion.animate(self, b'bloom', 1., 230)
        return True

    def get_bloom(self):
        return self._bloom

    def set_bloom(self, value):
        self._bloom = max(0., min(1., float(value)))
        self.refresh_changed()
        if self._bloom >= 1.:
            self._changed_spans = {}

    bloom = Property(float, get_bloom, set_bloom)

    def refresh_changed(self):
        if not self._changed_spans or (self.owner is not None and not isValid(self.owner)):
            return
        self._frames += 1
        blocker = QSignalBlocker(self.owner) if self.owner is not None else None
        try:
            for number in self._changed_spans:
                block = self.document().findBlockByNumber(number)
                if block.isValid():
                    self.rehighlightBlock(block)
        finally:
            if blocker is not None:
                blocker.unblock()
        if self.owner is not None:
            self.owner.viewport().update()

    def finish_bloom(self, *_):
        if self.motion is not None:
            self.motion.cancel(self, b'bloom')
        self.set_bloom(1.)

    def eventFilter(self, obj, event):
        if self.owner is not None and not isValid(self.owner):return False
        if obj is self.owner and event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
            self.finish_bloom()
        return super().eventFilter(obj, event)

    def highlightBlock(self, text):
        data = self.currentBlockUserData()
        if data is None:
            return
        transitioning = self._changed_spans.get(self.currentBlock().blockNumber(), ())
        for start, length, category in data.spans:
            fmt = self.formats[category]
            if self._bloom < 1. and (start, length, category) in transitioning:
                fmt = QTextCharFormat(fmt)
                # Start from a legible intermediate foreground, never invisible
                # text or a translucent screenshot. The final category is known.
                strength = self.motion.strength() if self.motion else 0.
                amount = 1. - .55 * strength * (1. - self._bloom)
                fmt.setForeground(blend(T('editor.text'), T('syntax.' + category), amount))
            self.setFormat(start, length, fmt)
