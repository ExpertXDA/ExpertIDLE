"""Finite feedback for everyday actions, without animating document contents.

All overlays are vector-only and input-transparent. No QWidget.grab(), native
child handles, graphics effects on dock trees, or continuous decoration timers.
Model selection, clicks and writes happen immediately; feedback follows them.
"""
from __future__ import annotations
import weakref
from shiboken6 import isValid
from PySide6.QtCore import Qt, QObject, QEvent, QRectF, QPointF, QTimer, Property, QModelIndex, QPersistentModelIndex
from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath
from PySide6.QtWidgets import (QApplication, QWidget, QAbstractItemView, QTreeView,
    QLineEdit, QAbstractSpinBox, QComboBox, QAbstractButton, QScrollBar, QStyleOptionSlider, QStyle)
from .design import C, Button
from .viewport_overlay import ViewportOverlay


def allowed(motion):
    return not motion.reduced and not motion.suspended and motion.enabled('interaction_animations') and motion.strength()>0


class ActionHalo(QWidget):
    """Animated border/ripple, never a second copy of a control's text."""
    def __init__(self, host, motion, kind='field'):
        super().__init__(host)
        self.host=host;self.motion=motion;self.kind=kind
        self._hover=0.;self._focus=0.;self._pulse=0.;self.origin=QPointF(host.rect().center())
        self.setProperty('_expert_action_overlay',True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.setGeometry(host.rect())
        self._connections=[];host.installEventFilter(self)
        self.focus_child=host.findChild(QLineEdit) if isinstance(host,(QAbstractSpinBox,QComboBox)) else None
        if self.focus_child:self.focus_child.installEventFilter(self)
        self.show();self.raise_()
        if isinstance(host,QAbstractButton):self.connect(host.clicked,self.clicked)
        elif isinstance(host,QComboBox):self.connect(host.activated,self.trigger)
        elif isinstance(host,QAbstractSpinBox) and hasattr(host,'valueChanged'):self.connect(host.valueChanged,self.trigger)
        elif isinstance(host,QScrollBar):self.connect(host.valueChanged,self.trigger)
    def connect(self,signal,callback):
        signal.connect(callback);self._connections.append((signal,callback))
    def getHover(self):return self._hover
    def setHover(self,v):self._hover=float(v);self.update()
    hover=Property(float,getHover,setHover)
    def getFocusLevel(self):return self._focus
    def setFocusLevel(self,v):self._focus=float(v);self.update()
    focusLevel=Property(float,getFocusLevel,setFocusLevel)
    def getPulse(self):return self._pulse
    def setPulse(self,v):self._pulse=float(v);self.update()
    pulse=Property(float,getPulse,setPulse)
    def change(self,prop,end,duration=160):
        if allowed(self.motion):self.motion.animate(self,prop,end,duration)
        else:
            self.motion.cancel(self,prop);self.setProperty(prop.decode(),0.)
    def clicked(self,*_):
        if not isValid(self.host):return
        if self.kind=='button' and self.host.underMouse():
            from PySide6.QtGui import QCursor
            self.origin=QPointF(self.host.mapFromGlobal(QCursor.pos()))
        else:self.origin=QPointF(self.host.rect().center())
        self.trigger()
    def trigger(self,*_):
        if not isValid(self.host):return
        if not self.host.isVisible() or not allowed(self.motion):return
        self.motion.cancel(self,b'pulse');self._pulse=1.;self.motion.animate(self,b'pulse',0.,360)
        self.raise_();self.update()
    def reset(self):
        for prop in (b'hover',b'focusLevel',b'pulse'):self.motion.cancel(self,prop)
        self._hover=self._focus=self._pulse=0.;self.update()
    def eventFilter(self,obj,event):
        if not isValid(self.host):return False
        kind=event.type()
        if obj is not self.host:
            if kind==QEvent.Type.FocusIn:self.change(b'focusLevel',1.,180)
            elif kind==QEvent.Type.FocusOut:self.change(b'focusLevel',0.,180)
            return False
        if kind==QEvent.Type.Resize:self.setGeometry(obj.rect())
        elif kind==QEvent.Type.Show:self.show();self.raise_()
        elif kind==QEvent.Type.Enter:self.change(b'hover',1.,120)
        elif kind==QEvent.Type.Leave:self.change(b'hover',0.,180)
        elif kind==QEvent.Type.FocusIn:self.change(b'focusLevel',1.,180)
        elif kind==QEvent.Type.FocusOut:self.change(b'focusLevel',0.,180)
        elif kind==QEvent.Type.Hide:self.reset()
        elif kind==QEvent.Type.MouseButtonPress:self.origin=QPointF(event.position())
        elif kind==QEvent.Type.EnabledChange and not obj.isEnabled():self.reset()
        return False
    def paintEvent(self,event):
        if not isValid(self.host) or not allowed(self.motion) or not self.host.isEnabled():return
        strength=max(self._focus,self._hover*.55,self._pulse)
        if strength<.002:return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=QRectF(self.rect()).adjusted(2,2,-2,-2)
        colour=QColor(C['cyan']);colour.setAlphaF(min(.7,strength*.7))
        if self.kind=='scroll':
            bar=self.host;opt=QStyleOptionSlider();bar.initStyleOption(opt)
            r=QRectF(bar.style().subControlRect(QStyle.ComplexControl.CC_ScrollBar,opt,QStyle.SubControl.SC_ScrollBarSlider,bar))
            if bar.orientation()==Qt.Orientation.Vertical:r.adjust(max(1,(r.width()-3-strength*3)/2),2,-max(1,(r.width()-3-strength*3)/2),-2)
            else:r.adjust(2,max(1,(r.height()-3-strength*3)/2),-2,-max(1,(r.height()-3-strength*3)/2))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(colour);p.drawRoundedRect(r,3,3)
        else:
            p.setPen(QPen(colour,1.25));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(r,7,7)
            if self._pulse>.001:
                path=QPainterPath();path.addRoundedRect(r,7,7);p.setClipPath(path)
                radius=(1-self._pulse)*(self.width()**2+self.height()**2)**.5
                ripple=QColor(C['cyan']);ripple.setAlphaF(self._pulse*.25)
                p.setPen(QPen(ripple,1.8));p.setBrush(Qt.BrushStyle.NoBrush);p.drawEllipse(self.origin,radius,radius)
        p.end()
    def dispose(self):
        self.reset()
        try:
            self.host.removeEventFilter(self)
            if self.focus_child:self.focus_child.removeEventFilter(self)
        except RuntimeError:pass
        for signal,callback in self._connections:
            try:signal.disconnect(callback)
            except (RuntimeError,TypeError):pass
        self._connections.clear();self.hide();self.deleteLater()


class ViewAccent(ViewportOverlay):
    """A travelling accent bound to model items, never to stale row numbers.

    Structural changes cancel geometry transitions before Qt changes the model.
    A single queued rebase runs after layout. Pixel geometry is never reused
    across insertion/removal/sort/reset/scroll or a changed root directory.
    """
    def __init__(self, view, motion):
        viewport=view.viewport();super().__init__(viewport)
        self.view=view;self.motion=motion;self._selection=QRectF();self._hover=QRectF()
        self._amount=0.;self._hoverAmount=0.;self._change=0.;self._changeRect=QRectF()
        self._connections=[];self._model_connections=[]
        self._hover_index=QPersistentModelIndex();self._change_index=QPersistentModelIndex()
        self._pending_index=QPersistentModelIndex();self._hover_pos=None
        self._structural=False;self._disposed=False;self.bound_model=None;self.bound_selection=None
        self.rebase_count=0
        self.geometry_timer=QTimer(self);self.geometry_timer.setSingleShot(True)
        self.geometry_timer.timeout.connect(self.rebase)
        self.setProperty('_expert_action_overlay',True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.setGeometry(viewport.rect())
        self._old_tracking=viewport.hasMouseTracking();viewport.setMouseTracking(True)
        viewport.installEventFilter(self);view.installEventFilter(self)
        self.connect(view.destroyed,self.owner_destroyed)
        self.ensure_model()
        self.connect(view.verticalScrollBar().valueChanged,self.reposition)
        self.connect(view.horizontalScrollBar().valueChanged,self.reposition)
        if isinstance(view,QTreeView):
            self.connect(view.expanded,self.branch);self.connect(view.collapsed,self.branch)
            self.connect(view.header().geometriesChanged,self.schedule_rebase)
        if hasattr(view,'rootDirectoryChanged'):self.connect(view.rootDirectoryChanged,self.root_changed)
        self.show();self.raise_()
    def root_changed(self):
        self.reset();self.schedule_rebase()
    def connect(self,signal,callback):signal.connect(callback);self._connections.append((signal,callback))
    def model_connect(self,signal,callback):signal.connect(callback);self._model_connections.append((signal,callback))
    def alive(self):return not self._disposed and isValid(self) and isValid(self.view)
    def owner_destroyed(self,*_):
        # QObject invalidates the view before destroying its viewport children.
        # Late viewport/focus/model events must not dereference that dead view.
        self._disposed=True
        if isValid(self.geometry_timer):self.geometry_timer.stop()
        for prop in (b'selection',b'amount',b'hover',b'hoverAmount',b'change'):self.motion.cancel(self,prop)
        self._connections.clear();self._model_connections.clear()
        self.bound_model=None;self.bound_selection=None
    def ensure_model(self):
        if not self.alive():return
        model=self.view.model();selection=self.view.selectionModel()
        if model is self.bound_model and selection is self.bound_selection:return
        self.reset()
        for signal,callback in self._model_connections:
            try:signal.disconnect(callback)
            except (RuntimeError,TypeError):pass
        self._model_connections.clear();self.bound_model=model;self.bound_selection=selection
        if selection:self.model_connect(selection.currentChanged,self.selected)
        if model:
            for signal in (model.rowsAboutToBeInserted,model.rowsAboutToBeRemoved,model.rowsAboutToBeMoved,
                           model.layoutAboutToBeChanged,model.modelAboutToBeReset):
                self.model_connect(signal,self.structure_start)
            for signal in (model.rowsRemoved,model.rowsMoved,model.layoutChanged,model.modelReset):
                self.model_connect(signal,self.schedule_rebase)
            self.model_connect(model.rowsInserted,self.rows_inserted)
            self.model_connect(model.dataChanged,self.changed)
    def getSelection(self):return self._selection
    def setSelection(self,v):
        old=self._selection;self._selection=QRectF(v);self.invalidate(old,self._selection)
    selection=Property(QRectF,getSelection,setSelection)
    def getHover(self):return self._hover
    def setHover(self,v):
        old=self._hover;self._hover=QRectF(v);self.invalidate(old,self._hover)
    hover=Property(QRectF,getHover,setHover)
    def getAmount(self):return self._amount
    def setAmount(self,v):self._amount=float(v);self.invalidate(self._selection)
    amount=Property(float,getAmount,setAmount)
    def getHoverAmount(self):return self._hoverAmount
    def setHoverAmount(self,v):self._hoverAmount=float(v);self.invalidate(self._hover)
    hoverAmount=Property(float,getHoverAmount,setHoverAmount)
    def getChange(self):return self._change
    def setChange(self,v):self._change=float(v);self.invalidate(self._changeRect)
    change=Property(float,getChange,setChange)
    def invalidate(self,*rects):
        for rect in rects:
            if not rect.isEmpty():self.update(rect.adjusted(-3,-3,3,3).toAlignedRect())
    def row_rect(self,index):
        if not self.alive():return QRectF()
        if not index.isValid() or index.model() is not self.view.model():return QRectF()
        r=QRectF(self.view.visualRect(QModelIndex(index)))
        if r.isEmpty() or not r.intersects(QRectF(self.rect())):return QRectF()
        r.setLeft(2);r.setRight(self.width()-3);return r.adjusted(0,1,0,-1)
    def selected(self,current,previous=None):
        if not self.alive():return
        if self._structural:self.schedule_rebase();return
        r=self.row_rect(current)
        if not allowed(self.motion) or r.isEmpty() or not self.view.isVisible():self.reset();return
        if self._selection.isEmpty():self._selection=r
        self.motion.animate(self,b'selection',r,190);self.motion.animate(self,b'amount',1.,130)
        self.raise_()
    def changed(self,top,bottom=None,*_):
        if not self.alive():return
        if self._structural:
            if top.isValid():self._pending_index=QPersistentModelIndex(top)
            self.schedule_rebase();return
        if not allowed(self.motion) or not self.view.isVisible():return
        r=self.row_rect(top)
        if r.isEmpty():return
        if (id(self),b'change') in self.motion.active:return
        self._change_index=QPersistentModelIndex(top)
        self._changeRect=r;self._change=1.;self.motion.animate(self,b'change',0.,420)
    def structure_start(self,*_):
        if not self.alive():return
        self.geometry_timer.stop();self._structural=True
        for prop in (b'selection',b'amount',b'hover',b'hoverAmount',b'change'):self.motion.cancel(self,prop)
        self._selection=QRectF();self._hover=QRectF();self._changeRect=QRectF()
        self._amount=self._hoverAmount=self._change=0.;self._change_index=QPersistentModelIndex()
        self.update()
    def schedule_rebase(self,*_):
        if self.alive() and self.view.isVisible() and not self.geometry_timer.isActive():self.geometry_timer.start(0)
    def rows_inserted(self,parent,first,last):
        if not self.alive():return
        model=self.view.model()
        if model and last-first<128:self._pending_index=QPersistentModelIndex(model.index(first,0,parent))
        else:self._pending_index=QPersistentModelIndex()
        self.schedule_rebase()
    def branch(self,index):
        if not self.alive():return
        self.structure_start();self._pending_index=QPersistentModelIndex(index);self.schedule_rebase()
    def rebase(self):
        if not self.alive():return
        structural=self._structural;self._structural=False;self.rebase_count+=1
        pending=self._pending_index;self._pending_index=QPersistentModelIndex()
        if structural:self.reposition()
        else:self.relayout()
        if pending.isValid():self.changed(QModelIndex(pending))
    def relayout(self):
        if not self.alive():return
        # A harmless LayoutRequest must not abort/restart a dataChanged pulse.
        # Keep the same finite animation, updating only its item's coordinates.
        if not allowed(self.motion) or not self.view.isVisible():self.reset();return
        target=self.row_rect(self.view.currentIndex())
        animation=self.motion.active.get((id(self),b'selection'))
        if animation is None or animation.endValue()!=target:
            self.motion.cancel(self,b'selection');self._selection=target
        self._amount=1. if not target.isEmpty() else 0.
        if self._change_index.isValid():
            rect=self.row_rect(self._change_index)
            if rect.isEmpty():self.motion.cancel(self,b'change');self._change=0.
            self._changeRect=rect
        if self._hover_index.isValid():
            self.motion.cancel(self,b'hover');self._hover=self.row_rect(self._hover_index)
            if self._hover.isEmpty():self._hoverAmount=0.
        self.update()
    def reposition(self,*_):
        if not self.alive():return
        for prop in (b'selection',b'amount',b'hover',b'hoverAmount',b'change'):self.motion.cancel(self,prop)
        self._change=0.;self._changeRect=QRectF();self._change_index=QPersistentModelIndex()
        self._hover=QRectF();self._hoverAmount=0.;self._hover_index=QPersistentModelIndex()
        self._selection=self.row_rect(self.view.currentIndex()) if allowed(self.motion) and self.view.isVisible() else QRectF()
        self._amount=1. if not self._selection.isEmpty() else 0.
        self.update()
    def reset(self,*_):
        if not isValid(self):return
        self.geometry_timer.stop();self._structural=False
        for prop in (b'selection',b'amount',b'hover',b'hoverAmount',b'change'):self.motion.cancel(self,prop)
        self._selection=QRectF();self._hover=QRectF();self._changeRect=QRectF()
        self._hover_index=QPersistentModelIndex();self._change_index=QPersistentModelIndex();self._pending_index=QPersistentModelIndex()
        self._hover_pos=None;self._amount=self._hoverAmount=self._change=0.;self.update()
    def eventFilter(self,obj,event):
        if not self.alive():return False
        kind=event.type()
        if obj is self.view.viewport():
            if kind==QEvent.Type.Resize:self.setGeometry(obj.rect());self.schedule_rebase()
            elif kind==QEvent.Type.MouseMove and allowed(self.motion) and not self._structural:
                self._hover_pos=event.position().toPoint();index=self.view.indexAt(self._hover_pos)
                if QPersistentModelIndex(index)!=self._hover_index:
                    self._hover_index=QPersistentModelIndex(index);r=self.row_rect(index)
                    if not r.isEmpty():
                        if self._hover.isEmpty():self._hover=r
                        self.motion.animate(self,b'hover',r,125);self.motion.animate(self,b'hoverAmount',.65,125)
                    else:self.motion.animate(self,b'hoverAmount',0.,140)
            elif kind==QEvent.Type.Leave:
                self._hover_pos=None;self._hover_index=QPersistentModelIndex()
                self.motion.animate(self,b'hoverAmount',0.,140) if allowed(self.motion) else self.reset()
        if kind==QEvent.Type.Hide:self.reset()
        elif kind==QEvent.Type.Show:self.show();self.raise_();self.ensure_model();self.schedule_rebase()
        elif kind==QEvent.Type.LayoutRequest:self.schedule_rebase()
        return False
    def paintEvent(self,event):
        if not self.alive() or not allowed(self.motion) or self._structural:return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setClipRect(self.rect())
        strength=self.motion.strength()
        for r,value,color in ((self._hover,self._hoverAmount,C['violet']),(self._selection,self._amount,C['cyan'])):
            if r.isEmpty() or value<.001:continue
            c=QColor(color);c.setAlphaF(min(.65,value*.65)*strength)
            p.setPen(QPen(c,1));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(r,5,5)
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(c);p.drawRoundedRect(QRectF(r.x(),r.y()+4,2,max(0,r.height()-8)),1,1)
        if self._change>.001 and self._change_index.isValid():
            r=self.row_rect(self._change_index)
            if not r.isEmpty():
                c=QColor(C['pink']);c.setAlphaF(.55*self._change*strength);p.setPen(Qt.PenStyle.NoPen);p.setBrush(c)
                p.drawRoundedRect(QRectF(r.x()+2,r.bottom()-2,r.width()*self._change,2),1,1)
        p.end()
    def dispose(self):
        if self._disposed:return
        self.reset();self._disposed=True
        try:
            self.view.viewport().removeEventFilter(self);self.view.removeEventFilter(self)
            self.view.viewport().setMouseTracking(self._old_tracking)
        except RuntimeError:pass
        for signal,callback in self._connections+self._model_connections:
            try:signal.disconnect(callback)
            except (RuntimeError,TypeError):pass
        self._connections.clear();self._model_connections.clear();self.hide();self.deleteLater()


class NavigationAccent(ViewportOverlay):
    """Location jump/save feedback without fading or delaying editable text."""
    def __init__(self,editor):
        super().__init__(editor.viewport());self.editor=editor;self.motion=editor.motion
        self._progress=0.;self._dirty=QRectF();self.kind='jump';self.setProperty('_expert_action_overlay',True)
        self.motion_effect='interaction_animations';self._range=None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.setGeometry(editor.viewport().rect())
        editor.viewport().installEventFilter(self);self.show()
    def getProgress(self):return self._progress
    def setProgress(self,v):
        self._progress=float(v)
        r=self.editor.cursorRect()
        if self.kind=='save':dirty=QRectF(0,0,self.width(),5)
        elif self.kind=='find':dirty=self.match_rect().adjusted(-3,-3,3,3)
        else:dirty=QRectF(0,r.y()-2,self.width(),r.height()+4)
        self.update(self._dirty.united(dirty).toAlignedRect());self._dirty=dirty
    progress=Property(float,getProgress,setProgress)
    def match_rect(self):
        cursor=self.editor.textCursor()
        identity=(self.editor.revision,cursor.selectionStart(),cursor.selectionEnd())
        if identity!=self._range:return QRectF()
        end=QRectF(self.editor.cursorRect(cursor))
        cursor.setPosition(cursor.anchor())
        start=QRectF(self.editor.cursorRect(cursor))
        if start.y()!=end.y():
            return QRectF(2,end.top(),max(4,end.left()-2),end.height())
        return start.united(end).adjusted(-2,-1,2,1)
    def enabled(self,effect):
        return not self.motion.suspended and bool(self.motion.strength()) and self.motion.enabled(effect)
    def start(self,kind='jump'):
        effect='search_match' if kind=='find' else 'interaction_animations'
        if not isValid(self.editor) or not self.enabled(effect) or not self.editor.isVisible():return
        self.kind=kind;self.motion_effect=effect;self.motion.cancel(self,b'progress')
        cursor=self.editor.textCursor()
        self._range=(self.editor.revision,cursor.selectionStart(),cursor.selectionEnd()) if kind=='find' else None
        self.setProgress(1.)
        self.motion.animate(self,b'progress',0.,{'save':520,'jump':620,'find':360}[kind]);self.raise_()
    def eventFilter(self,obj,event):
        if not isValid(self.editor):return False
        if event.type()==QEvent.Type.Resize:self.setGeometry(obj.rect())
        elif event.type()==QEvent.Type.Hide:self.motion.cancel(self,b'progress');self._progress=0.
        return False
    def paintEvent(self,event):
        if not isValid(self.editor) or not self.enabled(self.motion_effect) or self._progress<.001:return
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=QColor(C['cyan'] if self.kind=='save' else C['violet']);c.setAlphaF(self._progress*.7)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(c)
        if self.kind=='save':
            length=max(10,self.width()*(1-self._progress));p.drawRoundedRect(QRectF((self.width()-length)/2,0,length,2.5),1,1)
        elif self.kind=='find':
            rect=self.match_rect()
            if not rect.isEmpty():
                c=QColor(C['cyan']);c.setAlphaF(self._progress*.82)
                p.setPen(QPen(c,1.3));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(rect,4.,4.)
        else:
            r=self.editor.cursorRect();p.drawRoundedRect(QRectF(1,r.y(),3,r.height()),1.5,1.5)
            c.setAlphaF(self._progress*.12);p.setBrush(c);p.drawRect(QRectF(0,r.y(),self.width(),r.height()))
        p.end()


def feedback(editor,kind='jump'):
    if kind=='find' and (not editor.motion.enabled('search_match') or not editor.motion.strength()):
        return
    if not hasattr(editor,'action_accent'):editor.action_accent=NavigationAccent(editor)
    editor.action_accent.start(kind)


class ActionMotion(QObject):
    """Install visual-only controllers on app-owned controls, including dialogs."""
    def __init__(self,root):
        super().__init__(root);self.root=root;self.items={};self._closed=False
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.scan)
        QApplication.instance().installEventFilter(self);self.scan()
    def owns(self,widget):
        current=widget
        while current is not None:
            if current is self.root:return True
            current=current.parentWidget()
        return False
    def motion_for(self,widget):
        current=widget
        while current is not None:
            if hasattr(current,'motion'):return current.motion
            current=current.parentWidget()
        return self.root.motion
    def eventFilter(self,obj,event):
        if self._closed:return False
        if event.type()==QEvent.Type.Show and isinstance(obj,QWidget) and not obj.property('_expert_action_overlay') and self.owns(obj):
            if not self.timer.isActive():self.timer.start(0)
        return False
    def scan(self):
        if self._closed:return
        for widget in self.root.findChildren(QWidget):
            if id(widget) in self.items:
                if isinstance(self.items[id(widget)],ViewAccent):self.items[id(widget)].ensure_model()
                continue
            if widget.property('_expert_action_overlay'):continue
            controller=None;motion=self.motion_for(widget)
            if isinstance(widget,QAbstractItemView) and widget.model() is not None and widget.selectionModel() is not None:
                controller=ViewAccent(widget,motion)
                if isinstance(widget,QTreeView):widget.setAnimated(allowed(motion))
            elif isinstance(widget,(QLineEdit,QAbstractSpinBox,QComboBox)):
                # The spin/combo owns its text field; avoid double halo borders.
                if isinstance(widget,QLineEdit) and isinstance(widget.parentWidget(),(QAbstractSpinBox,QComboBox)):continue
                controller=ActionHalo(widget,motion)
            elif isinstance(widget,QAbstractButton):controller=ActionHalo(widget,motion,'button')
            elif isinstance(widget,QScrollBar):controller=ActionHalo(widget,motion,'scroll')
            if controller:
                identity=id(widget);self.items[identity]=controller
                widget.destroyed.connect(lambda *_,i=identity:self.items.pop(i,None))
    def configure(self):
        for controller in list(self.items.values()):
            try:
                controller.reset()
                if isinstance(controller,ViewAccent) and isinstance(controller.view,QTreeView):controller.view.setAnimated(allowed(controller.motion))
            except RuntimeError:pass
    def dispose(self):
        self._closed=True;self.timer.stop();QApplication.instance().removeEventFilter(self)
        for controller in list(self.items.values()):
            try:controller.dispose()
            except RuntimeError:pass
        self.items.clear()
