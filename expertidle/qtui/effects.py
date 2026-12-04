"""DPI-aware effects: finite transitions and content-driven background blur.

No timers run for static decoration. Content stays live and interactive beneath
transparent overlays; code and dialogs are never raster-scaled in steady state.
"""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt, QRectF, QPointF, QPoint, Property, QTimer, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient, QPainterPath
from PySide6.QtWidgets import (QWidget,QFrame,QLabel,QGraphicsBlurEffect,
                               QGraphicsDropShadowEffect,QVBoxLayout)
from .design import C
from .materials import paint_material, motion_for


class Surface(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent); self.setObjectName('workspace_surface')
    def paintEvent(self,event):
        p=QPainter(self)
        paint_material(p,self.rect(),motion_for(self));p.end()


class MotionBand(QWidget):
    """Accent line drawn only in its narrow strip."""
    def __init__(self,motion,effect,duration,parent=None):
        super().__init__(parent)
        self.motion=motion;self.motion_effect=effect;self.duration=duration;self._progress=1.
        self.accent='base.cyan'
        self.setFixedHeight(3)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=value;self.update()
    progress=Property(float,getProgress,setProgress)

    def play(self):
        if not self.isVisible() or self.motion.suspended or not self.motion.strength() or not self.motion.enabled(self.motion_effect):
            return
        self.motion.cancel(self,b'progress');self.setProgress(0.)
        self.motion.animate(self,b'progress',1.,self.duration)

    def hideEvent(self,event):
        self.motion.cancel(self,b'progress');self.setProgress(1.)
        super().hideEvent(event)

    def paintEvent(self,event):
        painter=QPainter(self)
        gradient=QLinearGradient(0.,0.,float(self.width()),0.)
        gradient.setColorAt(0.,theme_rgba('base.cyan',115))
        gradient.setColorAt(.62,theme_rgba('base.violet',65))
        gradient.setColorAt(1.,theme_rgba('base.pink',20))
        painter.fillRect(QRectF(0.,0.,self.width(),1.),gradient)
        if self._progress<1.:
            length=min(175.,self.width()*.55)
            center=(self.width()+length)*self._progress-length/2.
            sweep=QLinearGradient(center-length/2.,0.,center+length/2.,0.)
            sweep.setColorAt(0.,theme_rgba('base.cyan',0))
            sweep.setColorAt(.5,theme_rgba(self.accent,int(245*self.motion.strength())))
            sweep.setColorAt(1.,theme_rgba('base.pink',0))
            painter.fillRect(QRectF(center-length/2.,0.,length,2.),sweep)
        painter.end()


class TrafficBand(MotionBand):
    """One bounded cue per burst of output, with no trailing timer."""
    def __init__(self,motion,effect):
        super().__init__(motion,effect,360)
        self._last=0.

    def arrived(self,tone='base.cyan'):
        import time
        now=time.monotonic()
        if self.progress<1. or now-self._last<.42:return
        self._last=now
        self.accent=tone
        self.play()


class SessionStatus(QLabel):
    motion_effect='session_status'
    colors={'offline':'faint','ready':'green','starting':'violet','busy':'cyan',
            'recording':'pink','input':'pink','warning':'amber'}

    def __init__(self,motion,effect='session_status'):
        super().__init__('Готово')
        self.motion=motion;self.motion_effect=effect;self.state='offline';self._phase=1.
        self.setContentsMargins(18,0,3,0)

    def getPhase(self):return self._phase
    def setPhase(self,value):self._phase=value;self.update()
    phase=Property(float,getPhase,setPhase)

    def set_state(self,state,text):
        if self.state==state and self.text()==text:return
        self.state=state;self.setText(text)
        self.motion.cancel(self,b'phase')
        if self.isVisible() and not self.motion.suspended and self.motion.enabled(self.motion_effect) and self.motion.strength():
            self.setPhase(0.);self.motion.animate(self,b'phase',1.,400)
        else:self.setPhase(1.)

    def hideEvent(self,event):
        self.motion.cancel(self,b'phase');self.setPhase(1.)
        super().hideEvent(event)

    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center=QPointF(8.,self.height()/2.)
        key='base.'+self.colors.get(self.state,'muted')
        if self._phase<1.:
            radius=3.+4.*self._phase
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(theme_rgba(key,round(210*(1.-self._phase)*self.motion.strength())),1.))
            painter.drawEllipse(center,radius,radius)
        painter.setBrush(QColor(T(key)));painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(center,3.,3.);painter.end()


class Backdrop(QWidget):
    """Refresh only when underlying content changes, at most ~11 captures/s.

    Only the app's own widget tree is sampled. A capped-resolution background is
    intentionally blurred; foreground text is never included in that blur layer.
    """
    def __init__(self,parent,motion):
        from .materials import bounded_snapshot
        pixmap=bounded_snapshot(parent,1000 if motion.economy else 1200)
        super().__init__(parent);self.motion=motion;self._capturing=False;self._closed=False
        self.refresh_count=0;self._connections=[];self._observed=set()
        self.setAutoFillBackground(False);self.setGeometry(parent.rect())
        self.image=QLabel(self);self.image.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
        self.image.setGeometry(self.rect())
        blur=QGraphicsBlurEffect(self.image)
        from .materials import enabled
        radius=getattr(motion,'dialog_blur',24)
        blur.setBlurRadius(radius if enabled(motion) and motion.enabled('palette_blur') else 0)
        blur.setBlurHints(QGraphicsBlurEffect.BlurHint.PerformanceHint);self.image.setGraphicsEffect(blur)
        self.veil=QWidget(self);self.veil.setGeometry(self.rect());theme_styles(self.veil, lambda: f'background:{theme_rgba("base.bg",160).name(QColor.NameFormat.HexArgb)};')
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(140 if motion.economy else 90)
        self.timer.timeout.connect(self.refresh)
        self.set_image(pixmap);self.watch_content();parent.installEventFilter(self)
        self.show();self.raise_()
    def set_image(self,pixmap):
        limit=1600 if not self.motion.economy else 1000
        factor=min(1.,limit/max(1,pixmap.width()))
        if factor<1.:
            dpr=pixmap.devicePixelRatio()
            pixmap=pixmap.scaled(max(1,round(pixmap.width()*factor)),max(1,round(pixmap.height()*factor)),
                                  Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
            pixmap.setDevicePixelRatio(dpr*factor)
        self.image.setPixmap(pixmap);self.refresh_count+=1
    def observe(self,obj,name):
        key=(id(obj),name)
        if key in self._observed:return
        signal=getattr(obj,name,None)
        if signal is None:return
        try:
            connection=signal.connect(self.invalidate);self._connections.append(connection);self._observed.add(key)
        except (RuntimeError,TypeError):pass
    def watch_content(self):
        from PySide6.QtWidgets import QAbstractItemView,QAbstractScrollArea,QPlainTextEdit,QTextEdit,QLineEdit,QLabel
        for widget in self.parentWidget().findChildren(QWidget):
            if self.isAncestorOf(widget) or widget is self or QWidget.window(widget) is not self.parentWidget():continue
            if isinstance(widget,(QPlainTextEdit,QTextEdit)):self.observe(widget.document(),'contentsChanged')
            if isinstance(widget,QLineEdit):self.observe(widget,'textChanged')
            if isinstance(widget,QAbstractScrollArea):
                self.observe(widget.horizontalScrollBar(),'valueChanged');self.observe(widget.verticalScrollBar(),'valueChanged')
            if isinstance(widget,QAbstractItemView) and widget.model():
                for name in ('dataChanged','rowsInserted','rowsRemoved','modelReset','layoutChanged'):
                    self.observe(widget.model(),name)
    def invalidate(self,*_):
        if self._closed or self._capturing or not self.isVisible():return
        if not self.timer.isActive():self.timer.start()
    def refresh(self):
        if self._closed or self._capturing or not self.isVisible():return
        self._capturing=True
        try:
            # No event loop is entered while the two backdrop-only children are
            # hidden, so the screen cannot expose the temporary capture state.
            self.image.hide();self.veil.hide()
            from .materials import bounded_snapshot
            pixmap=bounded_snapshot(self.parentWidget(),1000 if self.motion.economy else 1200)
            self.set_image(pixmap)
            self.image.show();self.veil.show();self.veil.raise_()
            self.watch_content()
        finally:
            self.image.show();self.veil.show();self._capturing=False
    def eventFilter(self,obj,event):
        if obj is self.parentWidget() and event.type()==QEvent.Type.Resize:
            self.setGeometry(obj.rect());self.image.setGeometry(self.rect());self.veil.setGeometry(self.rect());self.invalidate()
        return False
    def hideEvent(self,event):
        self._closed=True;self.timer.stop()
        from PySide6.QtCore import QObject
        for connection in self._connections:
            try:QObject.disconnect(connection)
            except (RuntimeError,TypeError):pass
        self._connections.clear();self._observed.clear();super().hideEvent(event)


class Reveal(QWidget):
    """Unfold live content behind a painted curtain, not a content screenshot.

    This is safe on dock children and on a native-glass main window: it never
    installs a graphics effect, changes HWND topology, or raster-scales text.
    """
    def __init__(self,host,motion,duration=280):
        old=getattr(host,'_opening_curtain',None)
        from shiboken6 import isValid
        if old is not None and isValid(old):old.finish()
        super().__init__(host);self.host=host;self.motion=motion;self._progress=0.;self.finished=False
        host._opening_curtain=self
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(host.rect());host.installEventFilter(self);self.show();self.raise_()
        if motion.reduced or motion.economy or not motion.enabled('surface_animations'):
            self.finish();return
        animation=motion.animate(self,b'progress',1.,duration)
        if animation:animation.finished.connect(self.finish)
        else:self.finish()
    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=max(0.,min(1.,float(value)));self.update()
    progress=Property(float,getProgress,setProgress)
    def finish(self):
        if self.finished:return
        self.finished=True;self.motion.cancel(self,b'progress')
        if getattr(self.host,'_opening_curtain',None) is self:self.host._opening_curtain=None
        self.host.removeEventFilter(self);self.hide();self.deleteLater()
    def eventFilter(self,obj,event):
        if obj is self.host:
            if event.type()==QEvent.Type.Resize:self.setGeometry(self.host.rect())
            elif event.type()==QEvent.Type.Hide:self.finish()
        return False
    def paintEvent(self,event):
        from .surface_motion import unfold_rect
        from .materials import paint_scene
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds=QRectF(self.rect());opening=unfold_rect(bounds,self._progress,'dialog')
        whole=QPainterPath();whole.addRect(bounds)
        hole=QPainterPath();hole.addRoundedRect(opening,12.,12.)
        painter.setClipPath(whole.subtracted(hole))
        paint_scene(painter,self.rect(),self.motion)
        painter.setClipping(False)
        if 0.<self._progress<1.:
            gradient=QLinearGradient(opening.topLeft(),opening.bottomRight())
            gradient.setColorAt(0,QColor(C['cyan']));gradient.setColorAt(1,QColor(C['pink']))
            painter.setOpacity(.25*(1-self._progress));painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(gradient,1.));painter.drawRoundedRect(opening,12.,12.)
        painter.end()


class DockPreview(QWidget):
    """Visual drag affordance; Qt itself owns docking, hit-testing and persistence."""
    def __init__(self,window,motion):
        super().__init__(window); self.window=window; self.motion=motion; self._strength=0.; self.zone=QRectF(); self.label='Закрепить панель'
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents); self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.hide()
    def getStrength(self):return self._strength
    def setStrength(self,v):self._strength=v;self.update()
    strength=Property(float,getStrength,setStrength)
    def getZone(self):return self.zone
    def setZone(self,value):self.zone=value;self.update()
    zoneRect=Property(QRectF,getZone,setZone)
    def set_target(self, rect, label):
        target=QRectF(rect).adjusted(5,5,-5,-5);self.label=label
        if self.zone.isEmpty() or not self.isVisible():self.zone=target
        elif self.zone!=target:self.motion.animate(self,b'zoneRect',target,160)
        self.setGeometry(self.window.rect());self.show();self.raise_()
        if self._strength<.99:self.motion.animate(self,b'strength',1.,110)
        self.update()
    def show_at(self,position):
        area=self.window.centralWidget().geometry(); r=QRectF(area)
        if position.x()<area.left()+area.width()*.25:r.setWidth(r.width()*.32)
        elif position.x()>area.right()-area.width()*.25:r.setLeft(r.right()-r.width()*.32)
        elif position.y()>area.center().y():r.setTop(r.bottom()-r.height()*.36)
        else:r.setHeight(r.height()*.36)
        self.zone=r.adjusted(7,7,-7,-7); self.setGeometry(self.window.rect()); self.show();self.raise_()
        self.motion.animate(self,b'strength',1.,100)
    def finish(self):
        self.motion.cancel(self,b'strength');self.motion.cancel(self,b'zoneRect');self.hide();self._strength=0.
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setOpacity(self._strength)
        p.setPen(QPen(QColor(C['cyan']),1.5));p.setBrush(theme_rgba('base.cyan', 26));p.drawRoundedRect(self.zone,12,12)
        p.setPen(QColor(C['white']));p.drawText(self.zone,Qt.AlignmentFlag.AlignCenter,self.label);p.end()


def floating_shadow(dock, floating):
    """Elevate the frame, never cache/repaint the dock's content as a shadow.

    Native floating windows already have an OS frame shadow. Keeping an effect
    on a dock which can become a child again risks offset/cached duplicates.
    """
    effect = dock.graphicsEffect()
    motion = motion_for(dock)
    if isinstance(effect, QGraphicsDropShadowEffect):
        if motion:
            motion.cancel(effect, b'blurRadius'); motion.cancel(effect, b'offset')
        dock.setGraphicsEffect(None)
    if motion:
        motion.animate(dock, b'elevation', 1. if floating else 0., 180)
    else:
        dock.setProperty('elevation', 1. if floating else 0.)
    # Also invalidate the old parent area when the window returns to the layout.
    parent = dock.parentWidget()
    if parent is not None:
        parent.update()
