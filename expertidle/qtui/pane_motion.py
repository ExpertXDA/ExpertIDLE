"""Paint-only transitions for existing editor/dock contents.

No tab is recreated, copied or resized. Live content is painted directly,
with a bounded edge accent; focus, input, scroll and document/terminal stay live.
"""
from __future__ import annotations
from PySide6.QtCore import QObject, QEvent, QTimer, Property, QRectF, QPointF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QColor, QPen
from PySide6.QtWidgets import QApplication, QTabBar, QWidget
from shiboken6 import isValid
from .surface_motion import SurfaceEffect


class PaneMotion(QObject):
    def __init__(self,root):
        super().__init__(root);self.root=root;self.motion=root.motion
        self.effects={};self.selected={};self.started=0;self.disposed=False
        root.tabifiedDockWidgetActivated.connect(self.activated)
        for key,dock in root.docks.items():
            dock.visibilityChanged.connect(lambda visible,k=key:self.visible(k,visible))
        QApplication.instance().installEventFilter(self)
        self.tab_ids={}
    def permitted(self,key):
        return not self.motion.reduced and not self.motion.suspended and self.motion.enabled(key) and self.motion.strength()>0
    def reveal(self,widget,key='pane_switch'):
        if widget is None or not isValid(widget) or not widget.isVisible():return
        effect=widget.graphicsEffect()
        if effect is not None and not isinstance(effect,SurfaceEffect):return
        if effect is None:
            effect=SurfaceEffect(widget,self.motion);effect.kind='page';widget.setGraphicsEffect(effect)
            self.effects[id(widget)]=effect
            widget.destroyed.connect(lambda *_,k=id(widget):self.effects.pop(k,None))
        if effect.isEnabled() and getattr(effect,'motion_effect',None)==key and effect.progress<1.:
            return  # visibilityChanged + activated must not restart one transition
        effect.motion_effect=key;effect.kind='page'
        if not self.permitted(key):effect.settle();return
        # Cancel a previously revealing peer; there is never a queue of visuals.
        for peer in list(self.effects.values()):
            if peer is not effect and isValid(peer):self.motion.cancel(peer,b'progress');peer.settle()
        effect.open();self.started+=1
    def editor_changed(self,widget):
        if not self.root._restoring:self.reveal(widget,'tab_animations')
    def visible(self,key,visible):
        dock=self.root.docks[key]
        if not visible:
            effect=self.effects.get(id(dock.widget()))
            if effect is not None and isValid(effect):
                self.motion.cancel(effect,b'progress');effect.settle()
            self.selected={group:value for group,value in self.selected.items() if value!=key}
            return
        if not self.root._restoring and self.root._revealed:
            self.activate_key(key,dock)
    def activated(self,dock):
        for key,d in self.root.docks.items():
            if d is dock:self.activate_key(key,dock);return
    def activate_key(self,key,dock):
        peers=self.root.tabifiedDockWidgets(dock)
        if dock.isFloating():return
        if not peers:
            self.reveal(dock.widget(),'panel_visibility')
            return
        group=tuple(sorted([dock.objectName()]+[d.objectName() for d in peers]))
        previous=self.selected.get(group);self.selected[group]=key
        if previous==key:return
        self.reveal(dock.widget(),'console_morph' if key in ('console','terminal') else 'pane_switch')
        morph=getattr(self.root,'console_morph',None)
        if morph and key in ('console','terminal'):morph.select(key)
    def finish(self):
        for effect in list(self.effects.values()):
            if isValid(effect):self.motion.cancel(effect,b'progress');effect.settle()
    def dispose(self):
        if self.disposed:return
        self.disposed=True;self.finish()
        app=QApplication.instance()
        if app:app.removeEventFilter(self)
    def eventFilter(self,obj,event):
        if self.disposed:return False
        # Native dock tab clicks and programmatic raises both reach the same
        # activation path. No changes to QMainWindow's docking identities.
        if obj is self.root and event.type()==QEvent.Type.Hide:self.finish()
        return False


class WindowClosingOverlay(QWidget):
    """Short client-area close transition that does not make DWM layered."""
    motion_effect='window_close'
    def __init__(self,window,motion,image):
        super().__init__(window);self.motion=motion;self.image=image;self._progress=0.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.setGeometry(window.rect())
        self.show();self.raise_()
    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=max(0.,min(1.,float(value)));self.update()
    progress=Property(float,getProgress,setProgress)
    def paintEvent(self,event):
        from .theme_runtime import T,theme_rgba
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),QColor(T('base.bg')))
        amount=1.-self._progress;r=QRectF(self.rect())
        inset_x=r.width()*self._progress*.055;inset_y=r.height()*self._progress*.12
        visible=r.adjusted(inset_x,inset_y,-inset_x,-inset_y)
        path=QPainterPath();path.addRoundedRect(visible,14.,14.);p.setClipPath(path)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(amount)
        p.drawPixmap(visible, self.image, QRectF(self.image.rect()))
        p.setOpacity(1.);p.setPen(QPen(theme_rgba('base.cyan',round(150*amount)),1.5));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(visible,14.,14.)
        p.end()


class WindowTransition(QObject):
    """Whole native window fade, not a blank curtain over a painted gray host.

    Offscreen has no compositor: progress is tested but not claimed as a native
    visual result. Window opacity is 1 outside short opening/accepted-close only.
    Glass density never uses this channel.
    """
    motion_effect='surface_animations'
    def __init__(self,window):
        super().__init__(window);self.window=window;self.motion=window.motion
        self._level=1.;self.closing=False;self.finished=False;self.callback=None;self.overlay=None
        self.windows=QApplication.platformName()=='windows'
        self.fade_windows = False
        self.native=QApplication.platformName() in ('xcb','cocoa','wayland')
        self.deadline=QTimer(self);self.deadline.setSingleShot(True);self.deadline.timeout.connect(self.complete_close)
    def level(self):return self._level
    def set_level(self,value):
        self._level=max(0.,min(1.,float(value)))
        if self.native or self.fade_windows:self.window.setWindowOpacity(self._level)
    levelValue=Property(float,level,set_level)
    def prepare(self):
        # Called while hidden, before the platform exposes a HWND/backing store.
        if self.native and not self.window.isVisible() and not self.motion.reduced and self.motion.enabled('surface_animations') and self.motion.strength()>0:
            self.set_level(0.)
    def open(self):
        if not self.motion.reduced and self.motion.enabled('surface_animations') and self.motion.strength()>0:
            if self.windows:
                self.window._native_backdrop.apply()
                self.fade_windows = self.can_fade()
            if not self.native:self.set_level(0.)
            a=self.motion.animate(self,b'levelValue',1.,240)
            if a:a.finished.connect(self.settle)
            else:self.settle()
        else:self.settle()
    def settle(self):
        if not self.closing:
            self.motion.cancel(self,b'levelValue');self.set_level(1.)
            self.fade_windows = False
            controller=getattr(self.window,'_native_backdrop',None)
            if controller:controller.schedule()
    def can_fade(self):
        controller = getattr(self.window, '_native_backdrop', None)
        return bool(self.windows and controller and controller.result.effective == 'transparent')

    def close_after(self,callback):
        if self.finished:return False
        if self.closing:return True
        if (self.motion.reduced or self.motion.suspended or self.window.isMinimized()
                or not self.motion.enabled('window_close') or self.motion.strength()<=0):
            return False
        self.closing=True;self.callback=callback
        self.motion.cancel(self,b'levelValue')
        self.motion_effect = 'window_close'
        self.fade_windows = self.can_fade()
        if self.windows and not self.fade_windows:
            from .materials import bounded_snapshot
            image = bounded_snapshot(self.window, 1400)
            if not image.isNull():
                self.overlay=WindowClosingOverlay(self.window,self.motion,image)
                a=self.motion.animate(self.overlay,b'progress',1.,260)
                if a:
                    a.finished.connect(self.complete_close);self.deadline.start(min(1800,a.duration()+120))
                    return True
        a=self.motion.animate(self,b'levelValue',0.,260)
        if a:
            a.finished.connect(self.complete_close);self.deadline.start(min(1800,a.duration()+120))
            return True
        QTimer.singleShot(0,self,self.complete_close)
        return True
    def complete_close(self):
        if self.finished or not self.closing:return
        self.deadline.stop();self.finished=True;self.closing=False
        if self.overlay is not None and isValid(self.overlay):self.overlay.hide();self.overlay.deleteLater()
        self.overlay=None;callback=self.callback;self.callback=None
        if callback:callback()
    def cancel(self):
        self.deadline.stop();self.callback=None;self.closing=False
        if self.overlay is not None and isValid(self.overlay):self.overlay.hide();self.overlay.deleteLater()
        self.overlay=None
        self.motion.cancel(self,b'levelValue')
        if not self.finished:
            self.set_level(1.)
        self.fade_windows = False
