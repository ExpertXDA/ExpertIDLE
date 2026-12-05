"""Chrome for owned Qt dialogs: transparent outside, branded inside before Show.

Native file pickers/UAC are not modified.
Title-bar input uses QWindow system operations, not a polling drag loop.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, QEvent, QPoint, QPointF, QRectF, Property
from PySide6.QtGui import QPainter, QColor, QLinearGradient, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (QWidget, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QSizePolicy, QMenu, QMenuBar, QPushButton)
from .design import Button, ElidedLabel, app_icon
from .theme_runtime import T, theme_styles, theme_rgba


class CaptionButton(QPushButton):
    """Font-independent window controls, painted at the current Qt scale."""
    motion_effect = 'buttons'

    def __init__(self, symbol, label, parent, motion):
        super().__init__(parent)
        self.symbol = symbol
        self.motion = motion
        self._hover = 0.
        self._press = 0.
        self.setFixedSize(38, 29)
        self.set_label(label)
        self.pressed.connect(lambda: motion.animate(self, b'pressLevel', 1., 85))
        self.released.connect(lambda: motion.animate(self, b'pressLevel', 0., 130))

    def get_hover(self):
        return self._hover

    def set_hover(self, value):
        self._hover = value
        self.update()

    def get_press(self):
        return self._press

    def set_press(self, value):
        self._press = value
        self.update()

    hoverLevel = Property(float, get_hover, set_hover)
    pressLevel = Property(float, get_press, set_press)

    def enterEvent(self, event):
        self.motion.animate(self, b'hoverLevel', 1., 140)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.motion.animate(self, b'hoverLevel', 0., 160)
        super().leaveEvent(event)

    def set_label(self, label):
        self.setAccessibleName(label)
        self.setToolTip(label)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        ink = 'base.white'
        if self._hover or self._press:
            accent = 'base.pink' if self.symbol == 'close' else 'base.cyan'
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme_rgba(accent, max(42*self._hover, 75*self._press)))
            p.drawRoundedRect(bounds, 6, 6)
            if self.symbol == 'close':
                ink = accent
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(T('focus')), 1.3))
            p.drawRoundedRect(bounds, 6, 6)
        p.translate(QRectF(self.rect()).center())
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(T(ink)), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.symbol == 'minimize':
            p.drawLine(QPointF(-5, 0), QPointF(5, 0))
        elif self.symbol == 'maximize':
            p.drawRoundedRect(QRectF(-5, -5, 10, 10), 1, 1)
        elif self.symbol == 'restore':
            p.drawRoundedRect(QRectF(-6, -2, 8, 8), 1, 1)
            path = QPainterPath(QPointF(-2, -4))
            path.lineTo(-2, -6)
            path.lineTo(6, -6)
            path.lineTo(6, 2)
            path.lineTo(4, 2)
            p.drawPath(path)
        else:
            p.drawLine(QPointF(-4, -4), QPointF(4, 4))
            p.drawLine(QPointF(-4, 4), QPointF(4, -4))
        p.end()


class MainChrome(QWidget):
    """ExpertIDLE title bar with native system move and Snap support."""
    def __init__(self,window,motion):
        super().__init__(window);self.window=window;self.motion=motion
        self.native_maximize_pressed = False
        self.setObjectName('expert_main_chrome');self.setFixedHeight(43)
        row=QHBoxLayout(self);row.setContentsMargins(12,8,9,6);row.setSpacing(9)
        mark=QLabel();mark.setPixmap(app_icon().pixmap(23,23));row.addWidget(mark)
        self.title=ElidedLabel('ExpertIDLE', self)
        self.title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.title.setMaximumWidth(228)
        self.title.setObjectName('main_chrome_title');row.addWidget(self.title)
        self.menu=QMenuBar(self);self.menu.setNativeMenuBar(False);self.menu.setMinimumWidth(0);self.menu.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding);row.addWidget(self.menu)
        row.addStretch(1)
        self.controls=QWidget(self);buttons=QHBoxLayout(self.controls);buttons.setContentsMargins(0,0,0,0);buttons.setSpacing(3)
        self.minimize = CaptionButton('minimize', 'Свернуть окно', self.controls, motion)
        self.maximize = CaptionButton('maximize', 'Развернуть окно', self.controls, motion)
        self.close_button = CaptionButton('close', 'Закрыть окно', self.controls, motion)
        self.close_button.setToolTip('Закрыть окно · Alt+F4')
        for button, callback in ((self.minimize, window.showMinimized),
                                 (self.maximize, self.toggle_maximized),
                                 (self.close_button, window.close)):
            button.clicked.connect(callback)
            buttons.addWidget(button)
        row.addWidget(self.controls);window.windowTitleChanged.connect(self.title_changed);window.installEventFilter(self)
        theme_styles(self,lambda:'''QLabel#main_chrome_title {font-weight:650;padding-right:6px;} QMenuBar {background:transparent;border:0;padding:0 3px;} QMenuBar::item {padding:5px 8px;border-radius:6px;background:transparent;} QMenuBar::item:selected {background:rgba(121,223,255,28);}''')
    def title_changed(self,text):
        value=text or 'ExpertIDLE';parts=value.split(' — ')
        self.title.setText('ExpertIDLE'+((' · '+parts[0]) if len(parts)>1 and parts[0]!='ExpertIDLE' else ''))
        self.title.setToolTip(self.title.text())
    def toggle_maximized(self):
        backdrop = self.window._native_backdrop
        if backdrop.hwnd and backdrop.backend.api is not None:
            backdrop.backend.api.toggle_maximized(backdrop.hwnd)
        elif self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()
    def maximize_contains(self, window_pos):
        return self.maximize.rect().contains(self.maximize.mapFrom(self.window, window_pos))
    def set_native_maximize_pressed(self, pressed):
        self.native_maximize_pressed = pressed
        self.motion.animate(self.maximize, b'pressLevel', float(pressed), 85 if pressed else 130)
    def eventFilter(self,obj,event):
        if obj is self.window and event.type()==QEvent.Type.WindowStateChange:
            maximized = self.window.isMaximized()
            self.maximize.symbol = 'restore' if maximized else 'maximize'
            self.maximize.set_label('Восстановить размер окна' if maximized else 'Развернуть окно')
            self.maximize.update()
        return False
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            handle=self.window.windowHandle()
            if handle is not None:handle.startSystemMove()
            event.accept()
        elif event.button()==Qt.MouseButton.RightButton:
            menu=QMenu(self)
            menu.addAction('Восстановить' if self.window.isMaximized() else 'Развернуть', self.toggle_maximized)
            menu.addAction('Свернуть',self.window.showMinimized);menu.addSeparator();menu.addAction('Закрыть',self.window.close)
            menu.exec(event.globalPosition().toPoint())
        else:super().mousePressEvent(event)
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.toggle_maximized();event.accept()
        else:super().mouseDoubleClickEvent(event)
    def paintEvent(self,event):
        painter=QPainter(self)
        fill=QLinearGradient(0.,0.,float(self.width()),0.)
        fill.setColorAt(0.,QColor(T('detail.1a2538')));fill.setColorAt(.28,QColor(T('base.panel')))
        fill.setColorAt(.76,QColor(T('base.panel')));fill.setColorAt(1.,QColor(T('detail.201c30')))
        painter.fillRect(self.rect(),fill)
        edge=QLinearGradient(0.,0.,float(self.width()),0.)
        edge.setColorAt(0.,theme_rgba('base.cyan',120));edge.setColorAt(.46,theme_rgba('base.violet',60))
        edge.setColorAt(1.,theme_rgba('base.pink',90))
        painter.fillRect(QRectF(0.,self.height()-1.,self.width(),1.),edge);painter.end()


class DialogChrome(QWidget):
    def __init__(self, dialog, motion):
        super().__init__(dialog)
        self.dialog=dialog; self.motion=motion; self.setObjectName('expert_dialog_chrome')
        self.setFixedHeight(38);self.setGeometry(0,0,dialog.width(),38)
        row=QHBoxLayout(self);row.setContentsMargins(12,3,5,3);row.setSpacing(8)
        mark=QLabel();mark.setPixmap(app_icon().pixmap(22,22));row.addWidget(mark)
        self.label=QLabel(dialog.windowTitle() or 'ExpertIDLE');self.label.setMinimumWidth(0)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        row.addWidget(self.label,1)
        self.close_button=Button('',glyph='close',small=True,motion=motion)
        self.close_button.setToolTip('Закрыть окно');self.close_button.flat=True
        self.close_button.clicked.connect(dialog.reject);row.addWidget(self.close_button)
        dialog.setMouseTracking(True);self.setMouseTracking(True)
        dialog.installEventFilter(self);dialog.windowTitleChanged.connect(lambda text:self.label.setText(text or 'ExpertIDLE'))
        self.show();self.raise_()
    def eventFilter(self,obj,event):
        if obj is self.dialog and event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            self.setGeometry(0,0,obj.width(),38);self.raise_()
        if obj is self.dialog and event.type() in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress):
            edges=self.edges_at(event.position().toPoint())
            if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton and edges:
                handle=self.dialog.windowHandle()
                if handle is not None:return handle.startSystemResize(edges)
        return False
    def edges_at(self,point):
        edges=Qt.Edge(0);d=self.dialog
        if d.isMaximized() or d.minimumSize()==d.maximumSize():return edges
        if point.x()<5:edges|=Qt.Edge.LeftEdge
        elif point.x()>=d.width()-5:edges|=Qt.Edge.RightEdge
        if point.y()<5:edges|=Qt.Edge.TopEdge
        elif point.y()>=d.height()-5:edges|=Qt.Edge.BottomEdge
        return edges
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path=QPainterPath();path.addRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,8),12,12)
        p.setClipPath(path);p.fillRect(self.rect(),QColor(T('dialog.background')))
        p.setPen(QColor(T('base.line')));p.drawLine(10,self.height()-1,self.width()-10,self.height()-1);p.end()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            handle=self.dialog.windowHandle()
            if handle is not None:
                edges=self.edges_at(event.position().toPoint())
                handle.startSystemResize(edges) if edges else handle.startSystemMove()
            event.accept()
        elif event.button()==Qt.MouseButton.RightButton:
            menu=QMenu(self);menu.addAction('Закрыть',self.dialog.reject)
            menu.exec(event.globalPosition().toPoint())
        else:super().mousePressEvent(event)
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.dialog.minimumSize()!=self.dialog.maximumSize():
            self.dialog.showNormal() if self.dialog.isMaximized() else self.dialog.showMaximized()
        else:super().mouseDoubleClickEvent(event)


def prepare_dialog(dialog, motion):
    if (not isinstance(dialog,QDialog) or isinstance(dialog,QFileDialog) or
            getattr(dialog,'_expert_chrome',None) is not None):
        return False
    # A deliberately frameless palette has its own header already. It still
    # needs a truly transparent backing store before its first native handle.
    existing_frameless=bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
    dialog._expert_chrome_ready=True
    dialog.setWindowFlag(Qt.WindowType.FramelessWindowHint,True)
    dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
    dialog.setAutoFillBackground(False)
    palette=QPalette(dialog.palette());palette.setColor(QPalette.ColorRole.Window,Qt.GlobalColor.transparent);dialog.setPalette(palette)
    theme_styles(dialog,lambda:'QDialog {background:transparent;}')
    dialog.setWindowIcon(app_icon())
    if not existing_frameless:
        m=dialog.contentsMargins();dialog.setContentsMargins(m.left(),m.top()+38,m.right(),m.bottom())
        minimum=dialog.minimumHeight();dialog.setMinimumHeight(minimum+38)
        available=dialog.screen().availableGeometry().height() if dialog.screen() else 1000
        dialog.resize(dialog.width(),min(max(dialog.height()+38,dialog.minimumHeight()),available-24))
        dialog._expert_chrome=DialogChrome(dialog,motion)
    else:
        dialog._expert_chrome=False
    return True
