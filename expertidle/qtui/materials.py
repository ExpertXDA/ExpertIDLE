"""Shared translucent materials. Foreground content is never opacity-scaled.

The base scene is painted by ExpertIDLE, not a capture of the user's desktop.
Alpha in the panel fills is real compositing with the parent widget. Native
Windows Acrylic is deliberately not claimed by this cross-platform layer.
"""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt, QRectF, QPointF, Property
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QRadialGradient
from PySide6.QtWidgets import QFrame, QDockWidget


def motion_for(widget):
    node = widget
    while node is not None:
        if hasattr(node, 'motion'):
            return node.motion
        node = node.parentWidget()
    return None


def enabled(motion):
    return bool(motion is not None and getattr(motion, 'glass_enabled', True)
                and not getattr(motion, 'high_contrast', False))


def density(motion):
    try:
        return max(.65, min(1., float(getattr(motion, 'glass_density', .82))))
    except (ValueError, TypeError):
        return .82


def color(hex_value, alpha=255):
    value = QColor(hex_value); value.setAlpha(max(0, min(255, round(alpha))))
    return value


def paint_scene(painter, rect, motion):
    """Static, inexpensive background; no idle timer or desktop screenshot."""
    painter.fillRect(rect, QColor(T('base.bg')))
    if not enabled(motion):
        return
    r = QRectF(rect)
    wash = QLinearGradient(r.topLeft(), r.bottomRight())
    wash.setColorAt(0, QColor(T('detail.152b3a')))
    wash.setColorAt(.45, QColor(T('detail.111725')))
    wash.setColorAt(1, QColor(T('detail.2c1c31')))
    painter.fillRect(r, wash)
    for x, y, radius, shade, alpha in ((.02, .18, .75, T('motion.aurora_start'), 36),
                                      (.91, .62, .70, T('motion.aurora_end'), 33),
                                      (.42, 1.15, .67, T('base.violet'), 17)):
        gradient = QRadialGradient(QPointF(r.x()+r.width()*x, r.y()+r.height()*y),
                                   max(r.width(), r.height())*radius)
        gradient.setColorAt(0, color(shade, alpha)); gradient.setColorAt(1, color(shade, 0))
        painter.fillRect(r, gradient)


def paint_material(painter, rect, motion, *, raised=False, radius=13, header=False):
    """Draw only the material; child text and icons stay fully opaque."""
    painter.save(); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(rect).adjusted(.6, .6, -.6, -.6)
    opacity = density(motion) if enabled(motion) else 1.
    gradient = QLinearGradient(r.topLeft(), r.bottomRight())
    gradient.setColorAt(0, color(T('detail.263a4e') if raised else T('glass.tint'), 255*opacity))
    gradient.setColorAt(.48, color(T('detail.1a2538') if raised else T('detail.101725'), 255*opacity))
    gradient.setColorAt(1, color(T('detail.372b43') if raised else T('detail.201c30'), 255*opacity))
    if getattr(motion,'enabled',lambda *_:True)('soft_shadows'):
        edge=QColor(T('shadow'));edge.setAlpha(round(edge.alpha()*.12))
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(edge)
        painter.drawRoundedRect(r.translated(0,1.2),radius,radius)
    painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(gradient)
    painter.drawRoundedRect(r, radius, radius)
    # The top edge is a highlight, not a blurred copy of the foreground.
    outline = QLinearGradient(r.topLeft(), r.bottomRight())
    outline.setColorAt(0, color(T('detail.95ddf2'), 100 if raised else 67))
    outline.setColorAt(.45, color(T('detail.8295bd'), 50))
    outline.setColorAt(1, color(T('base.pink'), 77 if raised else 55))
    if getattr(motion, 'high_contrast', False):
        painter.setPen(QPen(QColor(T('detail.8097b5')), 1.3))
    else:
        painter.setPen(QPen(outline, 1.))
    painter.setBrush(Qt.BrushStyle.NoBrush); painter.drawRoundedRect(r, radius, radius)
    if enabled(motion):
        shine = QLinearGradient(r.topLeft(), r.topRight())
        shine.setColorAt(0, color(T('glass.highlight'), 4)); shine.setColorAt(.3, color(T('glass.highlight'), 58))
        shine.setColorAt(.75, color(T('detail.ffd6e9'), 23)); shine.setColorAt(1, color(T('detail.ffd6e9'), 0))
        painter.setPen(QPen(shine, 1.)); painter.drawLine(QPointF(r.left()+radius, r.top()+1), QPointF(r.right()-radius, r.top()+1))
    painter.restore()


class GlassCard(QFrame):
    def __init__(self, parent=None, motion=None, raised=False):
        super().__init__(parent)
        self.motion = motion or motion_for(parent); self.raised = raised
        self.setAutoFillBackground(False)
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_material(painter, self.rect(), self.motion, raised=self.raised,
                       radius=18 if self.raised else 12)
        painter.end()


class GlassDock(QDockWidget):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._elevation = 0.
        # Only top-level windows may prepare native transparency. Dock children
        # must keep normal parent-background propagation.
        from .native_backdrop import attach
        parent=self.parentWidget()
        controller=attach(self,getattr(parent,'data',{}))
        self.topLevelChanged.connect(lambda *_: (controller.prepare_surface(), controller.schedule()))
    def showEvent(self, event):
        super().showEvent(event)
        root=self.parentWidget();motion=motion_for(self)
        # Startup gets one whole-window curtain. Drag/reparent must stay live.
        dragging=getattr(getattr(root,'dock_drag',None),'drag',None)
        if (root is not None and not hasattr(root,'pane_motion') and getattr(root,'_revealed',False) and not dragging
                and motion is not None and motion.enabled('surface_animations')):
            from .effects import Reveal
            Reveal(self,motion,240)
    def getElevation(self):
        return self._elevation
    def setElevation(self, value):
        self._elevation = max(0., min(1., float(value)))
        self.update()
    elevation = Property(float, getElevation, setElevation)
    def paintEvent(self, event):
        painter = QPainter(self)
        # A floating Qt window has no parent surface to composite with.
        # Render the same app-owned base scene there, not the user's desktop.
        if self.isFloating():
            from .native_backdrop import active,paint_native_tint
            if active(self):paint_native_tint(painter,self.rect())
            else:paint_scene(painter, self.rect(), motion_for(self))
        paint_material(painter, self.rect(), motion_for(self))
        if self._elevation > .001:
            # Paint chrome only. A QGraphicsEffect on the entire dock re-captures
            # its children and can retain an offset copy across reparenting.
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for inset, alpha in ((1.5, 80), (2.5, 30), (3.5, 12)):
                painter.setPen(QPen(color(T('base.cyan'), alpha * self._elevation), 1.))
                painter.drawRoundedRect(QRectF(self.rect()).adjusted(inset,inset,-inset,-inset), 11, 11)
        painter.end()


def stylesheet(settings):
    """Transparent content reveals the material without fading glyphs."""
    if not settings.get('glass_enabled', True) or settings.get('high_contrast', False) or settings.get('theme','').startswith('High Contrast'):
        return ''
    return '''
QMainWindow {background:transparent;}
QWidget#panel_content {background:transparent;}
QFrame#topbar {background:rgba(17,24,38,205);border-bottom:1px solid rgba(121,223,255,45);}
QToolBar {background:rgba(12,18,29,180);}
QMenuBar {background:rgba(12,18,29,205);border-bottom:1px solid rgba(172,178,205,32);}
QStatusBar {background:rgba(10,16,27,220);border-top:1px solid rgba(121,223,255,43);}
QTreeWidget,QTreeView,QListWidget {background:transparent;alternate-background-color:rgba(180,170,225,9);}
QHeaderView::section {background:rgba(10,17,29,72);}
QPlainTextEdit,QTextEdit {background:rgba(8,12,22,86);}
QPlainTextEdit#console_output {background:rgba(8,12,22,70);}
QPlainTextEdit#console_input {background:rgba(8,16,27,150);}
QTabWidget::pane,QTabBar {background:transparent;}
QTabBar::tab {background:rgba(20,28,44,148);}
QTabBar::tab:selected {background:rgba(63,66,94,162);}
QMainWindow::separator {background:transparent;}
QMainWindow::separator:hover {background:rgba(121,223,255,65);}
QFrame#setting_card {background:rgba(21,33,50,192);border:1px solid rgba(144,174,209,50);}
'''


def bounded_snapshot(widget, limit=1200):
    """Render only our widget tree at a capped physical resolution.

    Used for blur and temporary closing layers. Native-DPI evidence captures
    and live foreground rendering use their own paths.
    """
    from PySide6.QtGui import QImage,QPixmap,QRegion
    from PySide6.QtWidgets import QWidget
    from PySide6.QtCore import QPoint
    ratio=min(float(widget.devicePixelRatioF()),limit/max(1,widget.width()),1000/max(1,widget.height()))
    image=QImage(max(1,round(widget.width()*ratio)),max(1,round(widget.height()*ratio)),QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image);painter.scale(ratio,ratio)
    try:
        widget.render(painter,QPoint(),QRegion(),QWidget.RenderFlag.DrawWindowBackground|QWidget.RenderFlag.DrawChildren)
    finally:painter.end()
    result=QPixmap.fromImage(image);result.setDevicePixelRatio(ratio)
    return result


def blurred_snapshot(widget, limit=1200, radius=24):
    """Blur a bounded app-only surface, never a full-resolution desktop."""
    from PySide6.QtWidgets import QGraphicsScene,QGraphicsPixmapItem,QGraphicsBlurEffect
    from PySide6.QtGui import QImage,QPixmap
    source=bounded_snapshot(widget,limit);dpr=source.devicePixelRatio();source.setDevicePixelRatio(1.)
    scene=QGraphicsScene();item=QGraphicsPixmapItem(source);scene.addItem(item)
    blur=QGraphicsBlurEffect();blur.setBlurRadius(radius*dpr)
    blur.setBlurHints(QGraphicsBlurEffect.BlurHint.PerformanceHint);item.setGraphicsEffect(blur)
    scene.setSceneRect(QRectF(source.rect()))
    image=QImage(source.size(),QImage.Format.Format_ARGB32_Premultiplied);image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image);scene.render(painter,QRectF(image.rect()),scene.sceneRect());painter.end()
    result=QPixmap.fromImage(image);result.setDevicePixelRatio(dpr);return result


class DialogMaterial(QFrame):
    """Frosted app-owned background for conventional Qt dialog client areas.

    Native window controls are retained. No screen/desktop capture, OS window
    opacity or whole-dialog blur is involved. Refreshes are content-driven.
    """
    def __init__(self,dialog,root,motion):
        super().__init__(dialog);self.root=root;self.motion=motion;self.image=None
        self._connections=[];self._refreshing=False;self.refresh_count=0
        from PySide6.QtCore import QTimer
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(110)
        self.timer.timeout.connect(self.refresh)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground);self.setAutoFillBackground(False)
        self.setGeometry(dialog.rect());dialog.installEventFilter(self)
    def activate(self):
        from PySide6.QtWidgets import QPlainTextEdit,QTextEdit,QAbstractItemView
        self.deactivate()
        from .native_backdrop import active
        if not enabled(self.motion) or active(self) or not getattr(self.motion,'dialog_blur',24):
            self.show();self.lower();self.update()
            return
        for widget in self.root.findChildren(QFrame):
            if QWidget_window(widget) is not self.root:continue
            signal=None
            if isinstance(widget,(QPlainTextEdit,QTextEdit)):signal=widget.document().contentsChanged
            if signal is not None:self._connections.append(signal.connect(self.invalidate))
            if isinstance(widget,QAbstractItemView) and widget.model():
                for name in ('dataChanged','rowsInserted','rowsRemoved','modelReset'):
                    self._connections.append(getattr(widget.model(),name).connect(self.invalidate))
        self.show();self.lower();self.refresh()
    def invalidate(self,*_):
        if self.isVisible() and not self._refreshing and not self.timer.isActive():self.timer.start()
    def refresh(self):
        if not self.isVisible() or self._refreshing:return
        self._refreshing=True
        try:
            from .native_backdrop import active
            radius=getattr(self.motion,'dialog_blur',24)
            self.image=blurred_snapshot(self.root,800 if self.motion.economy else 1200,radius) if radius and enabled(self.motion) and not active(self) else None
            self.refresh_count+=1;self.update()
        finally:self._refreshing=False
    def deactivate(self):
        from PySide6.QtCore import QObject
        self.timer.stop()
        self.image=None
        for connection in self._connections:
            QObject.disconnect(connection)
        self._connections.clear()
    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if obj is self.parentWidget():
            if event.type()==QEvent.Type.Resize:self.setGeometry(obj.rect());self.update()
            elif event.type()==QEvent.Type.Move:self.update()
            elif event.type()==QEvent.Type.Hide:self.deactivate()
        return False
    def paintEvent(self,event):
        from PySide6.QtCore import QPoint
        painter=QPainter(self)
        if getattr(self.parentWidget(),'_expert_chrome',None):
            from PySide6.QtGui import QPainterPath
            clip=QPainterPath();clip.addRoundedRect(QRectF(self.rect()),12,12);painter.setClipPath(clip)
        from .native_backdrop import active,paint_native_tint
        native=active(self)
        if native:paint_native_tint(painter,self.rect())
        else:paint_scene(painter,self.rect(),self.motion)
        if self.image is not None and enabled(self.motion) and not native:
            offset=self.mapToGlobal(QPoint())-self.root.mapToGlobal(QPoint())
            painter.drawPixmap(-offset,self.image)
            painter.fillRect(self.rect(),color(T('base.bg'),115))
        paint_material(painter,self.rect(),self.motion,raised=True,radius=0)
        painter.end()


def QWidget_window(widget):
    # Some existing panes store an owner in an attribute named `window`.
    from PySide6.QtWidgets import QWidget
    return QWidget.window(widget)
