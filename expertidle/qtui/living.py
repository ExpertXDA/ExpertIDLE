"""VE3 event-driven visual feedback. No screen copies, input delays or model writes.

OutputFlow paints only the last small batch of rows; a burst cancels the effect.
ConsoleMorph changes the header material of the *existing* dock, never replaces
its widgets. EditorTrail animates an accent, never the caret or text position.
"""
from __future__ import annotations
from collections import deque
import math
import time
from shiboken6 import isValid
from PySide6.QtCore import (QObject, Qt, QEvent, QTimer, Property, QRectF, QPointF,
                            QSignalBlocker)
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient
from PySide6.QtWidgets import QWidget
from .theme_runtime import T
from .design import blend
from .viewport_overlay import ViewportOverlay


def allowed(motion, key, widget):
    return bool(motion and motion.enabled(key) and motion.strength() > 0 and
                not motion.economy and not motion.suspended and widget.isVisible())


class OutputFlow(QObject):
    motion_effect = 'terminal_flow'
    MAX_ROWS = 24
    MAX_BATCH = 8192
    MAX_RATE = 24000

    def __init__(self, owner, motion=None):
        super().__init__(owner)
        self.owner = owner; self.motion = motion
        self._progress = 1.; self.rows = set(); self.started = 0; self.suppressed = 0
        self._traffic = deque(maxlen=128); self._last_start = 0.; self._quiet_until = 0.
        owner.installEventFilter(self)
        owner.verticalScrollBar().valueChanged.connect(self.finish)

    def eligible(self):
        if not allowed(self.motion, self.motion_effect, self.owner):
            return False
        if hasattr(self.owner, 'textCursor') and self.owner.textCursor().hasSelection():
            return False
        if getattr(self.owner, 'selection', None) is not None:
            return False
        screen = getattr(self.owner, 'screen', None)
        return not hasattr(screen, 'alternate') or screen.alternate is None

    def notify(self, rows, text, stable=True):
        """Text has already reached its model before this method is called."""
        now = time.monotonic(); size = len(text)
        self._traffic.append((now, size))
        while self._traffic and now - self._traffic[0][0] > 1.:
            self._traffic.popleft()
        overload = (size > self.MAX_BATCH or len(rows) > self.MAX_ROWS or
                    sum(n for _, n in self._traffic) > self.MAX_RATE or
                    now - self._last_start < .055)
        if overload:
            self._quiet_until = now + .3
        self.finish()
        if not stable or overload or now < self._quiet_until or not self.eligible():
            self.suppressed += 1
            return
        self.rows = set(rows)
        if not rows:
            return
        self._last_start = now; self.started += 1
        self.set_progress(0.)
        self.motion.animate(self, b'progress', 1., 180)

    def factor(self, row):
        if row not in self.rows or self._progress >= 1. or self.motion is None:
            return 1.
        # Even the first frame is legible. Delivery, copy and selection stay immediate.
        return 1. - .45 * self.motion.strength() * (1. - self._progress)

    def get_progress(self):
        return self._progress

    def set_progress(self, value):
        self._progress = max(0., min(1., float(value)))
        self.refresh()
        if self._progress >= 1.:
            self.rows.clear()

    progress = Property(float, get_progress, set_progress)

    def refresh(self):
        if not isValid(self.owner):return
        highlighter = getattr(self.owner, 'highlighter', None)
        if highlighter is not None and self.rows:
            blocker = QSignalBlocker(self.owner)
            try:
                for number in self.rows:
                    block = self.owner.document().findBlockByNumber(number)
                    if block.isValid():
                        highlighter.rehighlightBlock(block)
            finally:
                blocker.unblock()
        self.owner.viewport().update()

    def finish(self, *_):
        if self.motion:
            self.motion.cancel(self, b'progress')
        self.set_progress(1.)

    def eventFilter(self, obj, event):
        if not isValid(self.owner):return False
        if obj is self.owner and event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
            self.finish()
        return super().eventFilter(obj, event)


class EditorTrail(ViewportOverlay):
    """A narrow, moving line accent. Real caret/selection always update instantly."""
    def __init__(self, editor, key='fluid_cursor'):
        super().__init__(editor.viewport())
        self.editor = editor; self.motion = editor.motion; self.motion_effect = key
        self._rect = QRectF(); self._fade = 0.; self.target = QRectF(); self._line = -1
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        editor.viewport().installEventFilter(self); editor.installEventFilter(self)
        editor.verticalScrollBar().valueChanged.connect(self.snap)
        self.setGeometry(editor.viewport().rect()); self.show(); self.raise_()

    def target_rect(self):
        if not isValid(self.editor):return QRectF()
        r = self.editor.cursorRect()
        return QRectF(1., r.top()+1., 3., max(3., r.height()-2.))

    def go(self, force=False):
        if not isValid(self.editor):return
        number = self.editor.textCursor().blockNumber()
        self.target = self.target_rect()
        if not allowed(self.motion, self.motion_effect, self.editor):
            self.snap(); return
        if number == self._line and not force:
            return
        self._line = number
        if self._rect.isEmpty() or abs(self._rect.y()-self.target.y()) > self.height():
            self._rect = QRectF(self.target)
        self._fade = 1.
        self.motion.animate(self, b'accentRect', self.target, 150 if self.motion_effect=='fluid_cursor' else 260)
        self.motion.animate(self, b'accentFade', 0., 360 if self.motion_effect=='fluid_cursor' else 560)
        self.raise_(); self.update()

    def get_rect(self):return self._rect
    def set_rect(self, value):
        old = QRectF(self._rect); self._rect=QRectF(value)
        self.update(old.united(self._rect).adjusted(-3,-3,14,3).toAlignedRect())
    accentRect = Property(QRectF,get_rect,set_rect)
    def get_fade(self):return self._fade
    def set_fade(self,value):self._fade=float(value);self.update()
    accentFade = Property(float,get_fade,set_fade)

    def snap(self,*_):
        self.motion.cancel(self,b'accentRect');self.motion.cancel(self,b'accentFade')
        self._rect=self.target_rect();self._fade=0.;self.update()
    def eventFilter(self,obj,event):
        if not isValid(self.editor):return False
        if event.type() in (QEvent.Type.Hide,QEvent.Type.Close):self.snap()
        elif obj is self.editor.viewport() and event.type()==QEvent.Type.Resize:
            self.setGeometry(self.editor.viewport().rect());self.snap()
        return super().eventFilter(obj,event)
    def paintEvent(self,event):
        if self._fade<=0 or not allowed(self.motion,self.motion_effect,self.editor):return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=QColor(T('debug.current' if self.motion_effect=='debug_journey' else 'focus'))
        color.setAlpha(round(210*self._fade*self.motion.strength()))
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(color);p.drawRoundedRect(self._rect,1.5,1.5)
        color.setAlpha(round(32*self._fade*self.motion.strength()));p.setBrush(color)
        p.drawRoundedRect(self._rect.adjusted(0,-1,9,1),3,3);p.end()


class MorphAccent(QWidget):
    motion_effect='console_morph'
    def __init__(self,header,motion):
        super().__init__(header)
        self.motion=motion;self._progress=1.;self.previous='shell';self.current='shell'
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);header.installEventFilter(self)
        self.setGeometry(header.rect());self.show()
    def get_progress(self):return self._progress
    def set_progress(self,value):self._progress=float(value);self.update()
    progress=Property(float,get_progress,set_progress)
    def begin(self,previous,current):
        self.previous=previous;self.current=current
        self.set_progress(0.);self.raise_();self.motion.animate(self,b'progress',1.,260)
    def finish(self):self.motion.cancel(self,b'progress');self.set_progress(1.)
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Resize:self.setGeometry(obj.rect())
        elif event.type() in (QEvent.Type.Hide,QEvent.Type.Close):self.finish()
        return super().eventFilter(obj,event)
    def paintEvent(self,event):
        if self._progress>=1. or not allowed(self.motion,self.motion_effect,self):return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        a=T('shell.prompt') if self.previous=='console' else T('base.violet')
        b=T('shell.prompt') if self.current=='console' else T('base.violet')
        color=blend(a,b,self._progress);fade=(1-self._progress)*self.motion.strength()
        # Header-only material transition: not a pixmap of content or an opacity
        # effect on the dock, both caused ghost panes in older versions.
        color.setAlpha(round(30*fade));p.setPen(Qt.PenStyle.NoPen);p.setBrush(color)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1),9,9)
        g=QLinearGradient(0,0,max(1,self.width()),0)
        light=QColor(color);light.setAlpha(round(210*fade))
        clear=QColor(color);clear.setAlpha(0)
        g.setColorAt(0,clear);g.setColorAt(max(.01,min(.99,self._progress)),light);g.setColorAt(1,clear)
        p.setBrush(g);p.drawRoundedRect(QRectF(8,self.height()-3,max(1,self.width()-16),2),1,1);p.end()


class ConsoleMorph(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.motion=window.motion
        self.current=None;self.transitions=0;self.accents={}
        for key in ('console','terminal'):
            dock=window.docks[key]
            self.accents[key]=MorphAccent(dock.titleBarWidget(),self.motion)
        window.tabifiedDockWidgetActivated.connect(self.activated)
    def activated(self,dock):
        for key in self.accents:
            if dock is self.window.docks[key]:self.select(key);return
        self.current=None
    def select(self,key):
        if key not in self.accents:return
        previous=self.current;self.current=key
        if previous==key or previous is None:return
        for accent in self.accents.values():accent.finish()
        dock=self.window.docks[key]
        other=self.window.docks[previous]
        if other not in self.window.tabifiedDockWidgets(dock):return
        if not allowed(self.motion,'console_morph',dock):return
        self.transitions+=1;self.accents[key].begin(previous,key)
    def finish(self):
        for accent in self.accents.values():accent.finish()


class ExecutionTrace(QWidget):
    """Indeterminate execution, distinct input/pause; a finite result microburst."""
    def __init__(self,button,motion):
        super().__init__(button);self.motion=motion;self.button=button
        self.state='ready';self._phase=0.;self._result=0.;self.success=True
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);button.installEventFilter(self)
        self.setGeometry(button.rect());self.show();self.raise_()
    def get_phase(self):return self._phase
    def set_phase(self,value):self._phase=float(value);self.update()
    phase=Property(float,get_phase,set_phase)
    def get_result(self):return self._result
    def set_result(self,value):self._result=float(value);self.update()
    resultFade=Property(float,get_result,set_result)
    def set_state(self,state,force=False):
        if state==self.state and not force:return
        self.state=state;self.motion.cancel(self,b'phase');self._phase=0.
        if state in ('busy','starting','debug-running'):
            self.motion.cancel(self,b'resultFade');self._result=0.
            if allowed(self.motion,'execution_timeline',self):
                self.motion.loop(self,b'phase',0.,1.,1100)
        self.update()
    def result(self,success):
        self.success=bool(success);self.set_state('ready',True)
        if allowed(self.motion,'microburst',self):
            self._result=1.;self.motion.animate(self,b'resultFade',0.,520)
        else:self._result=0.
        self.update()
    def finish(self):
        self.motion.cancel(self,b'phase');self.motion.cancel(self,b'resultFade')
        self.state='ready';self._phase=0.;self._result=0.;self.update()
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Resize:self.setGeometry(obj.rect())
        elif event.type() in (QEvent.Type.Hide,QEvent.Type.Close):
            self.motion.cancel(self,b'phase');self.motion.cancel(self,b'resultFade');self._result=0.
        elif event.type()==QEvent.Type.Show:self.set_state(self.state,True)
        return super().eventFilter(obj,event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(Qt.PenStyle.NoPen)
        # Primary buttons use a contrasting foreground for small status shapes.
        line=QColor(T('button.text'));line.setAlpha(200)
        if self.motion.enabled('execution_timeline'):
            if self.state in ('busy','starting','debug-running'):
                start=8;span=max(1,self.width()-16);width=max(12,span*.22)
                x=start+(span-width)*(1-abs(2*self._phase-1))
                p.setBrush(line);p.drawRoundedRect(QRectF(x,self.height()-5,width,2),1,1)
            elif self.state in ('input','debug-paused'):
                p.setBrush(line)
                for n in range(3):p.drawEllipse(QPointF(self.width()/2-5+n*5,self.height()-5),1.2,1.2)
        if self._result>0 and allowed(self.motion,'microburst',self):
            color=QColor(T('motion.spark') if self.success else T('motion.ripple'))
            color.setAlpha(round(220*self._result*self.motion.strength()));p.setPen(QPen(color,1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            center=QPointF(20,self.height()/2);radius=6+15*(1-self._result)
            p.drawEllipse(center,radius,radius)
            for n in range(6):
                angle=n*math.pi/3
                p.drawLine(center+QPointF(math.cos(angle)*radius,math.sin(angle)*radius),
                           center+QPointF(math.cos(angle)*(radius+3),math.sin(angle)*(radius+3)))
        p.end()
