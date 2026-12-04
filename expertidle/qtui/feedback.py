"""Finite notifications and vector menu feedback. Native keyboard semantics stay intact."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt, QObject, QEvent, QTimer, Property, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QLabel, QMenu, QGraphicsOpacityEffect, QApplication
from .design import C, Button, Motion


def find_motion(parent):
    while parent is not None:
        motion = getattr(parent, 'motion', None)
        if motion is not None: return motion
        parent = parent.parentWidget()
    return Motion()


class MotionMenu(QMenu):
    """Native QMenu with a moving accent rail, not a rasterized replacement."""
    def __init__(self, *args, motion=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.motion = motion or find_motion(self.parentWidget())
        self._rail = QRectF(); self._opening = 1.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
        self.hovered.connect(self.highlight)
        theme_styles(self, lambda: TSS('QMenu {background:rgba(21,31,47,245);border:1px solid #53637B;border-radius:9px;padding:7px 5px;} QMenu::item {padding:8px 26px 8px 22px;border-radius:5px;color:#F3F5FF;} QMenu::item:selected {background:#29354B;} QMenu::item:disabled {color:#707A98;} QMenu::separator {height:1px;background:#30354B;margin:6px 12px;}'))
    def getRail(self): return self._rail
    def setRail(self, value): self._rail = value; self.update()
    rail = Property(QRectF, getRail, setRail)
    def getOpening(self): return self._opening
    def setOpening(self, value): self._opening = value; self.update()
    opening = Property(float, getOpening, setOpening)
    def highlight(self, action):
        if not action or action.isSeparator() or not action.isEnabled(): return
        target = QRectF(self.actionGeometry(action)).adjusted(3,5,-3,-5)
        if self._rail.isEmpty(): self._rail = target
        self.motion.animate(self, b'rail', target, 110)
    def showEvent(self, event):
        self._rail = QRectF(); self._opening = 0.
        super().showEvent(event); self.motion.animate(self, b'opening', 1., 140)
    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        self.highlight(self.activeAction())
    def hideEvent(self, event):
        self.motion.cancel(self, b'opening'); self.motion.cancel(self, b'rail')
        super().hideEvent(event)
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._rail.isEmpty():
            gradient = QLinearGradient(self._rail.topLeft(), self._rail.bottomLeft())
            gradient.setColorAt(0,QColor(C['cyan'])); gradient.setColorAt(1,QColor(C['pink']))
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(gradient)
            painter.drawRoundedRect(QRectF(self._rail.x(),self._rail.y(),2.5,self._rail.height()),1.2,1.2)
        if self._opening < 1:
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(theme_rgba('base.cyan', round(130 * (1 - self._opening))))
            painter.drawRoundedRect(QRectF(9,3,(self.width()-18)*self._opening,2),1,1)
        painter.end()


class Toast(QFrame):
    def __init__(self, manager, text, error=False):
        super().__init__(manager.host)
        self.manager = manager; self.motion = manager.motion; self.text = text
        self.error = error; self._progress = 0.; self.target = None; self.closing = False
        self.setObjectName('notification_card'); self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        theme_styles(self, lambda: TSS('QFrame#notification_card {background:#1B2233;border:1px solid #46516D;border-radius:11px;} QLabel {background:transparent;border:none;}'))
        self.setAccessibleName(('Ошибка: ' if error else '') + text)
        row = QHBoxLayout(self); row.setContentsMargins(13,11,8,11); row.setSpacing(10)
        mark = QLabel('!' if error else '✓'); theme_styles(mark, lambda: 'color:' + C['pink' if error else 'cyan'] + ';font-size:20px;font-weight:600;'); row.addWidget(mark)
        self.label = QLabel(text); self.label.setTextFormat(Qt.TextFormat.PlainText); self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.label,1)
        close = Button('', glyph='close', small=True, motion=self.motion); close.flat=True
        close.setToolTip('Закрыть уведомление'); close.clicked.connect(self.dismiss); row.addWidget(close)
        close.installEventFilter(self);self.label.installEventFilter(self)
        self.effect = QGraphicsOpacityEffect(self); self.setGraphicsEffect(self.effect)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(6500)
        self.timer.timeout.connect(self.dismiss)
    def getProgress(self): return self._progress
    def setProgress(self, value):
        self._progress = value; self.effect.setOpacity(max(0., min(1., value)))
        if self.target is not None: self.move(self.target.x()+round(18*(1-value)), self.target.y())
    progress = Property(float, getProgress, setProgress)
    def reveal(self):
        self.show(); self.raise_(); self.motion.animate(self, b'progress', 1., 180)
        if not self.error: self.timer.start()
    def dismiss(self):
        if self.closing: return
        self.closing=True; self.timer.stop()
        animation = self.motion.animate(self,b'progress',0.,130)
        if animation: animation.finished.connect(lambda:self.manager.remove(self))
        else: self.manager.remove(self)
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.FocusIn:self.timer.stop()
        elif event.type()==QEvent.Type.FocusOut and not self.underMouse() and not self.error and not self.closing:self.timer.start()
        return False
    def enterEvent(self, event): self.timer.stop(); super().enterEvent(event)
    def leaveEvent(self, event):
        if not self.error and not self.closing and not (QApplication.focusWidget() and self.isAncestorOf(QApplication.focusWidget())): self.timer.start()
        super().leaveEvent(event)
    def focusInEvent(self,event): self.timer.stop(); super().focusInEvent(event)
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(C['pink' if self.error else 'cyan']),2))
        p.drawLine(1,13,1,self.height()-13);p.end()


class Notifications(QObject):
    def __init__(self, host, motion):
        super().__init__(host); self.host=host; self.motion=motion; self.cards=[]
        host.installEventFilter(self)
    def push(self, text, error=False):
        text=str(text)[:1600]
        for card in self.cards:
            if card.text==text and not card.closing:
                if not card.error and not card.underMouse():card.timer.start()
                return card
        while len(self.cards)>=3:self.remove(self.cards[0])
        card=Toast(self,text,error);self.cards.append(card);self.reflow();card.reveal();return card
    def remove(self,card):
        if card not in self.cards:return
        self.cards.remove(card);card.timer.stop();self.motion.cancel(card,b'progress');card.hide();card.deleteLater();self.reflow()
    def reflow(self):
        from PySide6.QtCore import QPoint
        y=self.host.height()-self.host.statusBar().height()-15
        width=max(260,min(450,self.host.width()-42))
        for card in reversed(self.cards):
            card.setFixedWidth(width);card.layout().activate()
            card.setFixedHeight(max(58,min(220,card.sizeHint().height())))
            y-=card.height();card.target=QPoint(self.host.width()-width-18,y)
            card.setProgress(card._progress);y-=9
    def eventFilter(self,obj,event):
        if obj is self.host:
            if event.type()==QEvent.Type.Resize:self.reflow()
            elif event.type()==QEvent.Type.Hide:
                for card in self.cards:card.timer.stop()
            elif event.type()==QEvent.Type.Show:
                for card in self.cards:
                    if not card.error and not card.closing:card.timer.start()
        return False
    def clear(self):
        for card in self.cards[:]:self.remove(card)
