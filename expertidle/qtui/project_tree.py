"""Live, bounded row feedback for an asynchronously populated file tree.

QTreeView's cached whole-subtree expand animation is not used here: file system
rows can arrive during that animation. The delegate always paints the real model
at its final geometry. Only a small background/edge accent changes over time.
No text copies, native child windows, model writes, delayed input or idle timer.
"""
from __future__ import annotations
import time
from PySide6.QtCore import (Qt, QObject, QTimer, Property, QModelIndex,
                            QPersistentModelIndex, QRectF, QPoint, QEvent, Signal)
from PySide6.QtGui import QColor, QLinearGradient
from PySide6.QtWidgets import QTreeView, QStyledItemDelegate
from shiboken6 import isValid
from .theme_runtime import T


class ProjectRowDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        # Always let Qt paint the current name/icon/selection, never an old image.
        super().paint(painter, option, index)
        controller = self.parent().row_motion
        amount = controller.amount(index)
        if amount <= .001:
            return
        painter.save()
        painter.setClipRect(option.rect)
        r = QRectF(option.rect).adjusted(0, 1, -2, -1)
        color = QColor(T('motion.trail'))
        color.setAlphaF(.10 * amount)
        clear = QColor(color); clear.setAlpha(0)
        gradient = QLinearGradient(r.topLeft(), r.topRight())
        gradient.setColorAt(0, color); gradient.setColorAt(1, clear)
        painter.fillRect(r, gradient)
        color.setAlphaF(.65 * amount)
        painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(color)
        painter.drawRoundedRect(QRectF(r.left(), r.top()+4, 2., max(0., r.height()-8)), 1., 1.)
        painter.restore()


class ProjectRowMotion(QObject):
    motion_effect = 'project_tree'
    MAX_ROWS = 64
    MAX_BURST = 128

    def __init__(self, tree, motion):
        super().__init__(tree)
        self.tree = tree; self.motion = motion
        self._progress = 1.; self.rows = {}; self.pending = {}
        self.started = 0; self.suppressed = 0; self._burst = 0; self._quiet_until = 0.
        self.connections = []
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(24)
        self.timer.timeout.connect(self.flush)
        tree.expanded.connect(self.expanded); tree.collapsed.connect(self.finish)
        tree.verticalScrollBar().valueChanged.connect(self.finish)
        tree.horizontalScrollBar().valueChanged.connect(self.finish)
        tree.installEventFilter(self)

    def eligible(self):
        return bool(isValid(self.tree) and self.tree.isVisible() and
                    self.tree._want_motion and not self.motion.reduced and
                    not self.motion.suspended and not self.motion.economy and
                    self.motion.enabled('project_tree') and
                    self.motion.enabled('interaction_animations') and self.motion.strength()>0)

    def bind(self, model):
        self.finish()
        for signal, callback in self.connections:
            try: signal.disconnect(callback)
            except (RuntimeError, TypeError): pass
        self.connections.clear()
        if model is not None:
            for signal, callback in (
                (model.rowsInserted, self.inserted),
                (model.rowsAboutToBeRemoved, self.finish),
                (model.modelAboutToBeReset, self.finish),
                (model.layoutAboutToBeChanged, self.finish),
                (model.rowsAboutToBeMoved, self.finish),
            ):
                signal.connect(callback); self.connections.append((signal, callback))

    def visible(self, index):
        return bool(index.isValid() and index.model() is self.tree.model() and
                    self.tree.visualRect(QModelIndex(index)).intersects(self.tree.viewport().rect()))

    def inserted(self, parent, first, last):
        count = last-first+1
        self._burst += count
        if not self.eligible() or count > self.MAX_BURST or self._burst > self.MAX_BURST:
            self.finish(); self.suppressed += 1; self._quiet_until = time.monotonic()+.20
            return
        if time.monotonic() < self._quiet_until:
            return
        model = self.tree.model()
        # Bound enumeration too, not just drawing; a huge directory is never copied.
        for row in range(first, min(last+1, first+self.MAX_ROWS)):
            idx = model.index(row, 0, parent)
            if self.visible(idx):
                self.pending[QPersistentModelIndex(idx)] = None
                if len(self.pending) >= self.MAX_ROWS: break
        if self.pending and not self.timer.isActive(): self.timer.start()

    def expanded(self, parent):
        if not self.eligible(): return
        self.finish()
        # Only rows actually visible under this branch are eligible for feedback.
        index = self.tree.indexBelow(parent)
        for _ in range(self.MAX_ROWS):
            if not index.isValid(): break
            ancestor = index.parent(); inside = False
            while ancestor.isValid():
                if ancestor == parent: inside=True; break
                ancestor = ancestor.parent()
            if not inside or not self.visible(index): break
            self.pending[QPersistentModelIndex(index)] = None
            index = self.tree.indexBelow(index)
        if not self.pending: self.pending[QPersistentModelIndex(parent)] = None
        self.timer.start(0)

    def flush(self):
        self._burst = 0
        entries = [idx for idx in self.pending if self.visible(idx)][:self.MAX_ROWS]
        self.pending.clear()
        if not self.eligible() or not entries: return
        if (id(self), b'progress') in self.motion.active:
            # A stream of file events must not restart a never-ending timeline.
            self.finish(); self._quiet_until = time.monotonic()+.20; self.suppressed += 1
            return
        self.rows = {idx: n for n, idx in enumerate(entries)}
        self.started += 1; self._progress = 0.; self.refresh()
        a = self.motion.animate(self, b'progress', 1., 260)
        if a: a.finished.connect(self.finish)
        else: self.finish()

    def amount(self, index):
        if not self.rows or self._progress >= 1. or not self.eligible(): return 0.
        order = self.rows.get(QPersistentModelIndex(index))
        if order is None: return 0.
        # A small stagger within one finite timeline, not one timer per filename.
        delay = min(order, 6) * .018
        local = max(0., min(1., (self._progress-delay)/max(.1, 1.-delay)))
        return (1.-local) * self.motion.strength()

    def get_progress(self): return self._progress
    def set_progress(self, value):
        self._progress = max(0., min(1., float(value))); self.refresh()
    progress = Property(float, get_progress, set_progress)

    def refresh(self):
        if not isValid(self.tree): return
        for index in tuple(self.rows):
            if index.isValid():
                rect = self.tree.visualRect(QModelIndex(index))
                if rect.intersects(self.tree.viewport().rect()): self.tree.viewport().update(rect)

    def finish(self, *_):
        self.timer.stop(); self.pending.clear(); self._burst = 0
        self.motion.cancel(self, b'progress'); self._progress = 1.
        self.refresh(); self.rows.clear()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Close, QEvent.Type.Resize): self.finish()
        return False


class ProjectTreeView(QTreeView):
    rootDirectoryChanged = Signal()
    def __init__(self, motion, parent=None):
        super().__init__(parent)
        self.motion = motion; self._want_motion = True
        super().setAnimated(False)
        self.setUniformRowHeights(True)
        self.row_motion = ProjectRowMotion(self, motion)
        self.setItemDelegate(ProjectRowDelegate(self))

    def setAnimated(self, value):
        self._want_motion = bool(value)
        super().setAnimated(False)
        if hasattr(self, 'row_motion'): self.row_motion.finish()

    def setModel(self, model):
        super().setModel(model)
        if hasattr(self, 'row_motion'): self.row_motion.bind(model)

    def setRootIndex(self, index):
        if hasattr(self, 'row_motion'): self.row_motion.finish()
        super().setRootIndex(index)
        # No modelReset is emitted by a root change; let the accent rebind too.
        self.viewport().update()
        self.rootDirectoryChanged.emit()
