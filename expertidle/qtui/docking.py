"""Deterministic docking targets: the visible preview is also the committed target.

Qt owns the actual layout, its geometry animation, persistence and native floating
windows. This controller owns only title-bar dragging and Esc rollback.
"""
from __future__ import annotations
from PySide6.QtCore import QObject, QEvent, Qt, QPoint, QRect, QRectF, QTimer
from PySide6.QtWidgets import QApplication


class DockDragController(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.drag=None
        QApplication.instance().installEventFilter(self)
    def begin(self,dock,header,global_pos):
        if self.drag:self.cancel()
        self.drag={'dock':dock,'header':header,'press':QPoint(global_pos),'offset':global_pos-dock.frameGeometry().topLeft(),
                   'state':self.window.saveState(3),'geometry':dock.geometry(),'floating':dock.isFloating(),
                   'size':dock.size(),'started':False,'target':None}
    def move(self,global_pos):
        state=self.drag
        if not state:return
        dock=state['dock']
        if not state['started']:
            if (global_pos-state['press']).manhattanLength()<QApplication.startDragDistance():return
            state['started']=True
            # Keep the pointer on the title bar, independent of native frame thickness.
            offset=state['header'].mapFromGlobal(state['press'])
            state['offset']=QPoint(max(16,min(offset.x(),state['size'].width()-20)),max(12,min(offset.y(),32)))
            dock.setFloating(True);dock.resize(state['size']);dock.raise_()
            state['header'].grabMouse();state['header'].setCursor(Qt.CursorShape.ClosedHandCursor)
        dock.move(global_pos-state['offset'])
        local=self.window.mapFromGlobal(global_pos)
        target,rect,label=self.resolve(local,dock)
        state['target']=target
        self.window.dock_preview.set_target(rect,label) if target else self.window.dock_preview.finish()
    def resolve(self,position,dragged):
        window=self.window
        centre=window.centralWidget().geometry()
        area=window.rect().adjusted(50,centre.top(),-8,-window.statusBar().height()-8)
        if not area.contains(position):return None,QRectF(),''
        # A drop in the middle of another panel forms tabs, not an unrelated split.
        for key,dock in window.docks.items():
            if dock is dragged or dock.isFloating() or not dock.isVisible() or dock.visibleRegion().isEmpty():continue
            rect=QRect(dock.mapTo(window,QPoint(0,0)),dock.size())
            inner=rect.adjusted(int(rect.width()*.23),12,-int(rect.width()*.23),-12)
            if inner.contains(position):return ('tab',key),QRectF(rect),f'Объединить с «{dock.windowTitle()}»'
        dx=(position.x()-area.x())/max(1,area.width());dy=(position.y()-area.y())/max(1,area.height())
        edge=min((dx,'left'),(1-dx,'right'),(dy,'top'),(1-dy,'bottom'))[1]
        rect=QRectF(centre)
        if edge=='left':rect.setWidth(rect.width()*.34)
        elif edge=='right':rect.setLeft(rect.right()-rect.width()*.34)
        elif edge=='top':rect.setHeight(rect.height()*.36)
        else:rect.setTop(rect.bottom()-rect.height()*.36)
        return ('area',edge),rect,{'left':'Закрепить слева','right':'Закрепить справа','top':'Закрепить сверху','bottom':'Закрепить снизу'}[edge]
    def release(self,global_pos=None):
        state=self.drag
        if not state:return
        if state['started'] and global_pos is not None:self.move(global_pos)
        self.drag=None;self.window.dock_preview.finish()
        header=state['header'];header.releaseMouse();header.unsetCursor()
        if not state['started']:return
        dock=state['dock'];target=state['target']
        if not target:return  # dropped outside: keep a normal floating panel
        kind,name=target
        if kind=='tab':
            other=self.window.docks[name];area=self.window.dockWidgetArea(other)
            dock.setFloating(False);self.window.addDockWidget(area,dock);self.window.tabifyDockWidget(other,dock);dock.show();dock.raise_()
        else:
            areas={'left':Qt.DockWidgetArea.LeftDockWidgetArea,'right':Qt.DockWidgetArea.RightDockWidgetArea,
                   'top':Qt.DockWidgetArea.TopDockWidgetArea,'bottom':Qt.DockWidgetArea.BottomDockWidgetArea}
            dock.setFloating(False);self.window.addDockWidget(areas[name],dock);dock.show()
            orientation=Qt.Orientation.Horizontal if name in ('left','right') else Qt.Orientation.Vertical
            self.window.resizeDocks([dock],[300 if orientation==Qt.Orientation.Horizontal else 260],orientation)
        from .effects import Reveal
        if not self.window.motion.reduced:QTimer.singleShot(0,self,lambda:Reveal(dock,self.window.motion,210))
    def cancel(self):
        state=self.drag
        if not state:return
        self.drag=None;self.window.dock_preview.finish();state['header'].releaseMouse();state['header'].unsetCursor()
        if state['started']:
            self.window.restoreState(state['state'],3)
            if state['floating']:state['dock'].setFloating(True);state['dock'].setGeometry(state['geometry'])
    def eventFilter(self,obj,event):
        if self.drag and event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
            self.cancel();return True
        if self.drag and event.type()==QEvent.Type.ApplicationDeactivate:self.cancel()
        return False
