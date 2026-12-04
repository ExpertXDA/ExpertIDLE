"""Dock actions identify the pane, not whichever sibling currently has focus.

Visibility in a tabified QDockWidget is different from isVisible(). Reconcile
from the actual exposed region after Qt has laid out a dock activation. No poll.
"""
from __future__ import annotations
from PySide6.QtCore import QObject, QTimer, QEvent, Qt, QRectF, Property
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from .design import Button
from .theme_runtime import theme_rgba


class DockActivityButton(Button):
    def __init__(self,glyph,motion):
        super().__init__('',glyph=glyph,motion=motion)
        self._mark=0.
        self.toggled.connect(self.indicate)

    def getMark(self):return self._mark
    def setMark(self,value):self._mark=value;self.update()
    mark=Property(float,getMark,setMark)

    def indicate(self,checked):
        value=float(checked)
        if self.isVisible() and not self.motion.suspended:
            self.motion.animate(self,b'mark',value,220)
        else:self.setMark(value)

    def paintEvent(self,event):
        super().paintEvent(event)
        if self._mark<=0.:return
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme_rgba('base.cyan',int(245*self._mark)))
        height=5.+12.*self._mark
        painter.drawRoundedRect(QRectF(2.,(self.height()-height)/2.,3.,height),1.5,1.5)
        painter.end()


class DockNavigation(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.closed = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        self.connections = []
        for dock in window.docks.values():
            for signal in (dock.visibilityChanged, dock.topLevelChanged, dock.dockLocationChanged):
                signal.connect(self.schedule)
                self.connections.append((signal, self.schedule))
        window.tabifiedDockWidgetActivated.connect(self.schedule)
        self.connections.append((window.tabifiedDockWidgetActivated, self.schedule))
        window.installEventFilter(self)
        self.schedule()

    def exposed(self, key):
        dock = self.window.docks.get(key)
        return bool(dock and isValid(dock) and dock.isVisible() and
                    not dock.isMinimized() and not dock.visibleRegion().isEmpty())

    def schedule(self, *_):
        if not self.closed and not self.timer.isActive():
            self.timer.start(0)

    def sync(self):
        if self.closed or not isValid(self.window):
            return
        for key, button in self.window.activity_buttons.items():
            button.setChecked(self.exposed(key))
        # Do not serialize the decoration or change the saved dock layout.

    def select(self, key, *, toggle=False, focus=False):
        if self.closed:
            return
        dock = self.window.docks[key]
        if toggle and self.exposed(key):
            dock.hide()
        else:
            dock.show()
            dock.raise_()
            if focus:
                targets = {
                    'project': self.window.file_tree,
                    'variables': self.window.variable_filter,
                    'debug': self.window.stack,
                    'git': self.window.git_files,
                    'console': self.window.console.input,
                    'terminal': self.window.terminal.canvas,
                    'problems': self.window.problems,
                }
                targets.get(key, dock.widget()).setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.sync()
        self.schedule()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowStateChange):
            self.schedule()
        return False

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.window.removeEventFilter(self)
        for signal, callback in self.connections:
            try:
                signal.disconnect(callback)
            except (RuntimeError, TypeError):
                pass
        self.connections.clear()
