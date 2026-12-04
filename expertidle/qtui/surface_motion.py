"""Whole-surface transitions for owned Qt dialogs, menus, lists and tooltips.

Opening draws the real widget tree through a temporary effect at native scale.
Dismissal uses a short non-interactive native-resolution ghost; actions, focus,
modal results and input are never delayed by a decorative animation.
"""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import weakref
from PySide6.QtCore import Qt, QObject, QEvent, QTimer, Property, QRectF, QPointF, QPoint
from PySide6.QtGui import QBackingStore, QPainter, QPainterPath, QTransform, QRegion, QColor, QPen, QLinearGradient, QBrush
from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QMenu, QGraphicsEffect,
                              QComboBox, QFileDialog)
from shiboken6 import isValid


def unfold_rect(bounds, progress, kind='dialog', origin='top'):
    """Reveal geometry, not a scale transform of text. Coordinates stay local."""
    r = QRectF(bounds); p = max(0., min(1., float(progress)))
    if p >= 1.:
        return r
    if p <= 0.:
        return QRectF(r.center(), r.size() * 0.)
    if kind == 'page':
        width, height = r.width() * (.95 + .05*p), r.height() * p
    elif kind in ('menu', 'combo', 'tooltip'):
        width, height = r.width() * (.90 + .10*p), r.height() * p
    else:
        width, height = r.width() * (.84 + .16*p), r.height() * (.06 + .94*p)
    x = r.x() + (r.width()-width)/2.
    y = r.bottom()-height if origin == 'bottom' else (r.y() if kind != 'dialog' else r.center().y()-height/2.)
    return QRectF(x, y, width, height)


def surface_kind(widget):
    name = widget.metaObject().className()
    if isinstance(widget, QMenu): return 'menu'
    if name == 'QComboBoxPrivateContainer': return 'combo'
    if name == 'QTipLabel': return 'tooltip'
    if not widget.isWindow(): return 'page'
    return 'dialog'


class SurfaceEffect(QGraphicsEffect):
    """A live native-resolution reveal with a single, explicit coordinate space.

    Device-coordinate sourcePixmap + reset world transform follows Qt's effect
    contract. It avoids applying a child widget's parent offset a second time.
    Text is never resized. No cached source survives a completed transition.
    """
    def __init__(self, widget, motion):
        super().__init__(widget)
        self.motion = motion; self._progress = 1.; self.kind = surface_kind(widget)
        self.origin = 'top'; self.last_clip = QRectF(); self.last_source = QRectF()
        self.widget_ref=weakref.ref(widget)
        self.native_mask=widget.isWindow() and QApplication.platformName()=='windows'
        self.original_mask=QRegion(widget.mask());self.mask_active=False
        self.source_captures=0
    def getProgress(self): return self._progress
    def setProgress(self, value):
        self._progress = max(0., min(1., float(value)))
        widget=self.widget_ref()
        if self.native_mask and widget is not None and isValid(widget):
            # Win32 clips a pre-painted surface, rather than revealing an empty
            # transparent backing store produced by a whole-window effect.
            if self._progress>=1.:
                widget.setMask(self.original_mask);self.mask_active=False
            else:
                bounds=QRectF(widget.rect());self.last_source=bounds
                self.last_clip=unfold_rect(bounds,self._progress,self.kind,self.origin)
                path=QPainterPath();path.addRoundedRect(self.last_clip,9.,9.)
                region=QRegion(path.toFillPolygon().toPolygon())
                if region.isEmpty():region=QRegion(-2,-2,1,1) # empty region means clearMask
                if not self.original_mask.isEmpty():region &= self.original_mask
                widget.setMask(region);self.mask_active=True
        self.update()
    progress = Property(float, getProgress, setProgress)
    def draw(self, painter):
        if self.kind=='page':
            # Live contents are drawn directly. No full-editor pixmap per frame,
            # no black curtain, no fading text or moving hitboxes.
            self.drawSource(painter)
            if 0.<=self._progress<1.:
                bounds=self.sourceBoundingRect(Qt.CoordinateSystem.LogicalCoordinates)
                self.last_source=bounds;self.last_clip=bounds
                alpha = round(155 * (1-self._progress) * self.motion.strength())
                strip = QRectF(bounds.x(), bounds.y(), bounds.width(), 3.)
                accent = QLinearGradient(strip.topLeft(), strip.topRight())
                accent.setColorAt(0., theme_rgba('base.cyan', alpha))
                accent.setColorAt(.65, theme_rgba('base.violet', alpha))
                accent.setColorAt(1., theme_rgba('base.pink', 0))
                painter.save()
                painter.setPen(QPen(QBrush(accent), 2.))
                painter.drawLine(strip.topLeft(), strip.topRight())
                painter.restore()
            return
        if self._progress <= 0.:
            return
        if self._progress >= 1.:
            self.drawSource(painter)
            return
        offset = QPoint()
        self.source_captures+=1
        image = self.sourcePixmap(Qt.CoordinateSystem.DeviceCoordinates, offset,
                                  QGraphicsEffect.PixmapPadMode.NoPad)
        if image.isNull(): return
        bounds = QRectF(QPointF(offset), image.deviceIndependentSize())
        self.last_source = bounds
        self.last_clip = unfold_rect(bounds, self._progress, self.kind, self.origin)
        painter.save()
        painter.setWorldTransform(QTransform())
        clip = QPainterPath()
        clip.addRoundedRect(self.last_clip, 9., 9.)
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        painter.setOpacity(.25 + .75*self._progress)
        painter.drawPixmap(offset, image)
        painter.restore()
    def prime(self):
        self.motion.cancel(self, b'progress')
        self.setProgress(0.); self.setEnabled(not self.native_mask)
    def open(self):
        self.prime()
        duration = {'dialog':300, 'menu':220, 'combo':240, 'tooltip':170, 'page':230}[self.kind]
        animation = self.motion.animate(self, b'progress', 1., duration)
        if animation: animation.finished.connect(self.settle)
        else: self.settle()
    def settle(self):
        if not isValid(self): return
        self.setProgress(1.); self.setEnabled(False)


class Dismissal(QWidget):
    def __init__(self, host, motion, image, position, owner=None, kind='dialog', origin='top', separate=False, mask=None):
        flags=Qt.WindowType.Widget
        if separate:
            flags=(Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|
                   Qt.WindowType.WindowTransparentForInput|Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(host,flags); self.motion=motion; self.image=image; self.owner=owner
        self._progress=0.; self.finished=False; self.kind=kind; self.origin=origin
        self.snapshot_mask=mask
        self.motion_effect='dialog_close' if kind=='dialog' else 'surface_close'
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        if separate:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose,False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.move(position); self.resize(image.deviceIndependentSize().toSize())

    def stage(self,widget,api):
        handle,front=int(self.winId()),int(widget.winId())
        if not api.place_behind(handle,front):return False
        self.show()
        if not api.place_behind(handle,front):return False
        self.present_first_frame()
        return True

    def present_first_frame(self):
        # A newly shown QWidget can defer its first paint until Expose.
        # Submit this one frame before the close event can hide the source.
        store=QBackingStore(self.windowHandle())
        store.resize(self.size())
        region=QRegion(self.rect())
        store.beginPaint(region)
        painter=QPainter(store.paintDevice())
        try:
            self.draw_frame(painter)
        finally:
            painter.end()
            store.endPaint()
        store.flush(region)

    def start(self):
        if not self.isVisible():
            self.show();self.raise_()
        animation=self.motion.animate(self,b'progress',1.,290 if self.kind=='dialog' else 170)
        if animation:animation.finished.connect(self.finish)
        else:self.finish()
    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=value;self.update()
    progress=Property(float,getProgress,setProgress)
    def finish(self):
        if self.finished:return
        self.finished=True;self.motion.cancel(self,b'progress');self.hide();self.image=None;self.deleteLater()
    def paintEvent(self,event):
        if self.image is None:return
        painter=QPainter(self)
        self.draw_frame(painter)
        painter.end()

    def draw_frame(self,painter):
        amount=max(0.,1-self._progress)
        offset=QPointF()
        if self.kind=='dialog':
            rect=QRectF(self.rect())
            inset_x=rect.width()*.018*self._progress
            inset_y=rect.height()*.018*self._progress
            offset.setY(9.*self._progress)
            visible=rect.adjusted(inset_x,inset_y,-inset_x,-inset_y).translated(offset)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        else:
            visible=unfold_rect(self.rect(),amount,self.kind,self.origin)
        path=QPainterPath();path.addRoundedRect(visible,9.,9.)
        painter.setClipPath(path)
        if self.snapshot_mask is not None:
            painter.setClipRegion(self.snapshot_mask.translated(round(offset.x()),round(offset.y())),
                                  Qt.ClipOperation.IntersectClip)
        painter.setOpacity(amount)
        painter.drawPixmap(offset,self.image)


class SurfaceTransitions(QObject):
    """Scoped application filter; native/file-system dialogs are never replaced."""
    def __init__(self,root,motion):
        super().__init__(root);self.root=root;self.motion=motion;self.effects={};self.ghosts=[]
        self._grabbing=False;self._disposed=False;self.materials={};self._epochs={};self._pending={}
        QApplication.instance().installEventFilter(self)
        root.destroyed.connect(self.dispose)
    def dispose(self,*_):
        if self._disposed:return
        self._disposed=True
        app=QApplication.instance()
        if app and isValid(self):app.removeEventFilter(self)
        self.effects.clear();self.ghosts.clear();self.materials.clear();self._epochs.clear();self._pending.clear()
    def belongs(self,widget):
        node=widget
        while node is not None:
            if node is self.root:return True
            node=node.parentWidget()
        # Native Qt tooltips have no owner widget. Restrict them to the active
        # ExpertIDLE window instead of animating unrelated application windows.
        return widget.metaObject().className()=='QTipLabel' and QApplication.activeWindow() is self.root
    def eligible(self,widget):
        if not isinstance(widget,QWidget) or isinstance(widget,QFileDialog) or widget is self.root or not widget.isWindow():return False
        name=widget.metaObject().className()
        return (isinstance(widget,(QDialog,QMenu)) or
                name in ('QComboBoxPrivateContainer','QTipLabel')) and self.belongs(widget)
    def effect_for(self, widget):
        effect=widget.graphicsEffect()
        if effect is not None and not isinstance(effect,SurfaceEffect):return None
        if effect is None:
            effect=SurfaceEffect(widget,getattr(widget,'_surface_motion_override',self.motion));widget.setGraphicsEffect(effect)
            # C++-owned Qt popup wrappers may disappear immediately after the
            # Show event. Keep these wrappers until native destruction, or the
            # deferred open loses its target after prime(progress=0).
            native=widget.metaObject().className() in ('QTipLabel','QComboBoxPrivateContainer')
            ref=(lambda value=widget:value) if native else weakref.ref(widget)
            key=id(widget);self.effects[key]=(ref,weakref.ref(effect))
            widget.destroyed.connect(lambda *_,k=key:self.forget(k))
        parent=widget.parentWidget()
        if effect.kind=='combo' and parent is not None:
            effect.origin='bottom' if widget.mapToGlobal(QPoint()).y()<parent.mapToGlobal(QPoint()).y() else 'top'
        return effect
    def forget(self,key):
        self.effects.pop(key,None);self._epochs.pop(key,None)
    def permitted(self,widget=None,effect='surface_animations'):
        motion=getattr(widget,'_surface_motion_override',self.motion)
        return (not motion.reduced and not motion.suspended and motion.strength()>0
                and motion.enabled(effect)
                and getattr(motion,'effect_profiles',{}).get(effect,{}).get('duration',1)>0)
    def open(self,widget):
        if self._disposed or not self.root.isVisible() or not isValid(widget) or not widget.isVisible() or not self.eligible(widget):return
        key=id(widget)
        if isinstance(widget,QDialog):
            for combo in widget.findChildren(QComboBox):prepare_combo(combo)
        if isinstance(widget,QDialog) and (not widget.windowFlags() & Qt.WindowType.FramelessWindowHint or getattr(widget,'_expert_chrome',None)):
            from .materials import DialogMaterial
            layer=self.materials.get(key)
            if layer is None or not isValid(layer):
                layer=DialogMaterial(widget,self.root,getattr(widget,'_surface_motion_override',self.motion));self.materials[key]=layer
                widget.destroyed.connect(lambda *_,k=key:self.materials.pop(k,None))
            layer.activate()
        for ghost in self.ghosts[:]:
            if isValid(ghost) and ghost.owner==key:ghost.finish()
        self.ghosts=[g for g in self.ghosts if isValid(g) and not g.finished]
        effect=self.effect_for(widget)
        if effect is None:return
        if not self.permitted(widget):
            effect.settle();return
        effect.open()
    def close(self,widget):
        key=id(widget)
        self._epochs[key]=self._epochs.get(key,0)+1
        prepared=self._pending.pop(key,None)
        entry=self.effects.get(key)
        effect=entry[1]() if entry else None
        if prepared is None and entry is None:return
        if self.may_dismiss(widget):
            ghost=prepared if prepared is not None and not prepared.finished else self.dismissal(widget,effect)
            if ghost is not None:ghost.start()
        elif prepared is not None:
            prepared.finish()
        if effect and isValid(effect):
            effect.motion.cancel(effect,b'progress');effect.settle()

    def may_dismiss(self,widget):
        return (not self._grabbing and not self._disposed and self.root.isVisible()
                and not self.root.isMinimized() and not getattr(self.root,'_closing',False)
                and self.permitted(widget,'dialog_close' if isinstance(widget,QDialog) else 'surface_close'))

    def prepare_close(self,widget):
        if not self.may_dismiss(widget) or not widget.isVisible():return
        key=id(widget)
        entry=self.effects.get(key)
        if entry is None or key in self._pending:return
        from .native_backdrop import NativeBackdrop
        controller=getattr(self.root,'_native_backdrop',None)
        api=controller.backend.api if isinstance(controller,NativeBackdrop) and controller.native else None
        if api is None:return
        ghost=self.dismissal(widget,entry[1]())
        if ghost is None:return
        if not ghost.stage(widget,api):
            ghost.finish()
            return
        self._pending[key]=ghost
        QTimer.singleShot(0,self,lambda:self.discard_pending(key,ghost))

    def discard_pending(self,key,ghost):
        # A veto leaves the real window on screen. Only Hide can commit this copy.
        if self._pending.get(key) is ghost:
            self._pending.pop(key)
            if isValid(ghost):ghost.finish()

    def dismissal(self,widget,effect):
        kind=effect.kind if effect else surface_kind(widget)
        motion=getattr(widget,'_surface_motion_override',self.motion)
        dpr=widget.devicePixelRatioF()
        limit=920 if motion.economy else 1400
        self._grabbing=True
        try:
            if widget.width()*dpr>limit or widget.height()*dpr>1000:
                from .materials import bounded_snapshot
                image=bounded_snapshot(widget,limit)
            else:
                image=widget.grab()
            if image.isNull():return
            mask=widget.mask() if effect and isValid(effect) and effect.mask_active else None
            absolute=widget.mapToGlobal(QPoint())
            position=self.root.mapFromGlobal(absolute)
            separate=(QApplication.platformName() in ('windows','xcb','cocoa')
                      and (isinstance(widget,QDialog) or not self.root.rect().contains(widget.rect().translated(position))))
            self.ghosts=[g for g in self.ghosts if isValid(g) and not g.finished]
            while len(self.ghosts)>=3:self.ghosts.pop(0).finish()
            ghost=Dismissal(self.root,motion,image,absolute if separate else position,
                            id(widget),kind,effect.origin if effect else 'top',separate,mask)
            self.ghosts.append(ghost)
            return ghost
        finally:self._grabbing=False
    def finish_all(self):
        self._pending.clear()
        for key in self._epochs:self._epochs[key]+=1
        for widget_ref,effect_ref in list(self.effects.values()):
            effect=effect_ref()
            if effect and isValid(effect):
                effect.motion.cancel(effect,b'progress');effect.settle()
        for ghost in self.ghosts[:]:
            if isValid(ghost):ghost.finish()
        self.ghosts.clear()
    def eventFilter(self,obj,event):
        if self._disposed or self._grabbing or not isValid(self.root):return False
        kind=event.type()
        if kind==QEvent.Type.Polish and isinstance(obj,QDialog) and self.eligible(obj):
            from .chrome import prepare_dialog
            prepare_dialog(obj,getattr(obj,'_surface_motion_override',self.motion))
            # Prepare the material before first Show as well, never after a
            # platform gray frame has already been painted.
            if getattr(obj,'_expert_chrome',None):
                from .materials import DialogMaterial
                layer=DialogMaterial(obj,self.root,getattr(obj,'_surface_motion_override',self.motion))
                self.materials[id(obj)]=layer
                obj.destroyed.connect(lambda *_,k=id(obj):self.materials.pop(k,None))
                layer.show();layer.lower()
        if obj is self.root and kind==QEvent.Type.Hide:
            self.finish_all();return False
        if kind==QEvent.Type.Close and isinstance(obj,QDialog) and self.eligible(obj):
            self.prepare_close(obj)
            return False
        if kind not in (QEvent.Type.Show,QEvent.Type.Hide):return False
        if self.eligible(obj):
            if kind==QEvent.Type.Show:
                # Prime before the first paint, preventing a fully visible
                # first-frame flash. Epoch rejects callbacks after Hide/reopen.
                key=id(obj);epoch=self._epochs.get(key,0)+1;self._epochs[key]=epoch
                # Remove the previous dismissal synchronously, before the
                # reopened surface gets its first paint. A deferred open must
                # not leave the previous copy visible for one extra frame.
                for ghost in self.ghosts[:]:
                    if isValid(ghost) and ghost.owner==key:ghost.finish()
                self.ghosts=[g for g in self.ghosts if isValid(g) and not g.finished]
                plate=getattr(obj,'_expert_plate',None)
                if plate is not None:plate.constrain()
                effect=self.effect_for(obj)
                if effect is not None:
                    if self.permitted(obj):effect.prime()
                    else:effect.settle()
                ref=weakref.ref(obj)
                def begin():
                    widget=ref()
                    if widget and isValid(widget) and self._epochs.get(key)==epoch:
                        self.open(widget)
                QTimer.singleShot(0,self,begin)
            else:self.close(obj)
        return False


def reveal_content(widget,motion,effect_name='surface_animations'):
    """Animate a settings page without changing focus, layout or its text scale."""
    if widget is None:return
    node=widget.parentWidget()
    while node is not None:
        effect=node.graphicsEffect()
        if effect is not None and effect.isEnabled():return
        node=node.parentWidget()
    effect=widget.graphicsEffect()
    if effect is None:
        effect=SurfaceEffect(widget,motion);widget.setGraphicsEffect(effect)
    if not isinstance(effect,SurfaceEffect):return
    effect.motion_effect=effect_name
    if motion.reduced or not motion.enabled(effect_name):effect.settle()
    else:effect.open()


class PopupPlate(QWidget):
    """Explicit background for Qt popups whose font delegate bypasses QSS fills."""
    def __init__(self,popup,combo):
        super().__init__(popup);self.combo=combo
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAutoFillBackground(False);self.setGeometry(popup.rect())
        popup.installEventFilter(self);self.show();self.lower()
    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            self.setGeometry(obj.rect());self.lower()
            if event.type()==QEvent.Type.Show:QTimer.singleShot(0,self,self.constrain)
        return False
    def constrain(self):
        popup=self.parentWidget()
        if not popup.isVisible():return
        screen=popup.screen().availableGeometry()
        width=min(692,screen.width(),max(280,self.combo.width()+10))
        popup.setMinimumWidth(0);popup.setMaximumWidth(width)
        popup.resize(min(width,popup.width()),popup.height())
        x=max(screen.left(),min(popup.x(),screen.right()-popup.width()+1))
        if x!=popup.x():popup.move(x,popup.y())
        self.setGeometry(popup.rect());self.lower()
    def paintEvent(self,event):
        from PySide6.QtGui import QColor,QPen,QLinearGradient
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect()).adjusted(.5,.5,-.5,-.5)
        gradient=QLinearGradient(rect.topLeft(),rect.bottomRight())
        gradient.setColorAt(0,theme_rgba('detail.182436', 250));gradient.setColorAt(1,theme_rgba('detail.201c2d', 250))
        painter.setPen(QPen(QColor(T('detail.566780')),1.));painter.setBrush(gradient)
        painter.drawRoundedRect(rect,10,10);painter.end()


def prepare_combo(combo):
    """Keep Qt's model, font-preview delegate, keyboard and selection behavior."""
    view=combo.view();popup=QWidget.window(view)
    if popup.property('expert_prepared'):return
    popup.setProperty('expert_prepared',True);popup.setObjectName('expert_combo_popup')
    popup._expert_plate=PopupPlate(popup,combo)
    # Long font-family names may otherwise create a screen-wide popup.
    view.setMaximumWidth(680);popup.setMaximumWidth(692)
    # Configure transparency before its first Show/native handle creation.
    popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
    theme_styles(popup, lambda: TSS('QFrame#expert_combo_popup {background:rgba(22,32,49,246);border:1px solid #566780;border-radius:10px;padding:4px;} QAbstractItemView {background:transparent;border:0;outline:0;padding:3px;color:#F3F5FF;} QAbstractItemView::item {min-height:27px;padding:5px 10px;border-radius:5px;} QAbstractItemView::item:selected {background:#34455F;color:#F3F5FF;}'))
