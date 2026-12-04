"""Squeeze long stdout runs without replacing or deleting their text.

QTextBlock visibility is presentation only: copying, saving and search continue
using the retained transcript. The existing scrollback limit remains explicit.
No snapshots, executable links or external viewers are used.
"""
from __future__ import annotations
from dataclasses import dataclass
from PySide6.QtCore import QObject, QTimer, Qt, QRectF, QPointF
from PySide6.QtGui import QTextBlockUserData, QPainter, QPen, QColor
from PySide6.QtWidgets import QWidget, QToolTip
from .theme_runtime import T

class FoldTag(QTextBlockUserData):
    def __init__(self, identity): super().__init__(); self.identity = identity

@dataclass
class Fold:
    identity: int
    header: object = None
    count: int = 0
    collapsed: bool = False
    manual: bool | None = None

class FoldGutter(QWidget):
    def __init__(self, folds):
        super().__init__(folds.output); self.folds=folds; self.setMouseTracking(True)
        self.setAccessibleName('Сворачивание вывода консоли')
    def rows(self):
        output=self.folds.output; block=output.firstVisibleBlock(); result=[]
        while block.isValid():
            top=output.blockBoundingGeometry(block).translated(output.contentOffset()).top()
            if top>output.viewport().height():break
            if block.isVisible():
                fold=self.folds.at(block)
                if fold and fold.header==block and fold.count>=2:
                    result.append((top,output.blockBoundingRect(block).height(),fold))
            block=block.next()
        return result
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor(T('shell.background')))
        p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(QPen(QColor(T('base.cyan')),1.7))
        for y,height,fold in self.rows():
            cy=y+min(height,self.fontMetrics().height()+4)/2
            if fold.collapsed:
                p.drawLine(QPointF(10,cy-4),QPointF(15,cy));p.drawLine(QPointF(15,cy),QPointF(10,cy+4))
            else:
                p.drawLine(QPointF(8,cy-2),QPointF(12,cy+2));p.drawLine(QPointF(12,cy+2),QPointF(16,cy-2))
            p.save();font=p.font();font.setPointSizeF(8.5);p.setFont(font)
            p.setPen(QColor(T('base.muted')))
            p.drawText(QRectF(21,y,39,min(height,self.fontMetrics().height()+4)),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight,str(fold.count))
            p.restore()
        p.end()
    def fold_at(self,y):
        return next((fold for top,h,fold in self.rows() if top<=y<top+h),None)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.fold_at(event.position().y()):event.accept()
        else:super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        fold=self.fold_at(event.position().y())
        if fold and event.button()==Qt.MouseButton.LeftButton:self.folds.toggle(fold.identity);event.accept()
        else:super().mouseReleaseEvent(event)
    def mouseMoveEvent(self,event):
        fold=self.fold_at(event.position().y())
        self.setCursor(Qt.CursorShape.PointingHandCursor if fold else Qt.CursorShape.ArrowCursor)
        if fold:QToolTip.showText(event.globalPosition().toPoint(),f'{"Развернуть" if fold.collapsed else "Свернуть"} блок: {fold.count} строк. Текст сохранён в выводе.',self)
        else:QToolTip.hideText()
        super().mouseMoveEvent(event)

class OutputFolding(QObject):
    def __init__(self,output,enabled=True,threshold=50):
        super().__init__(output);self.output=output;self.enabled=bool(enabled);self.threshold=threshold
        self.folds={};self.serial=0;self.current=None;self.applying=False
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(35);self.timer.timeout.connect(self.rebuild)
        self.gutter=FoldGutter(self);self.output.setViewportMargins(64,0,0,0)
        self.output.updateRequest.connect(lambda *_:self.gutter.update())
        self.output.selectionChanged.connect(self.schedule)
    def geometry(self):
        rect=self.output.contentsRect();self.gutter.setGeometry(rect.left(),rect.top(),64,rect.height())
    def schedule(self):
        if not self.applying and not self.timer.isActive():self.timer.start()
    def at(self,block):
        data=block.userData() if block.isValid() else None
        return self.folds.get(data.identity) if isinstance(data,FoldTag) else None
    def append(self,kind,start):
        doc=self.output.document()
        if kind!='stdout':
            self.current=None
            # Prompt/input/error joined onto the same physical line must never
            # remain invisible as part of an earlier stdout block.
            block=start.block()
            if block.isValid() and isinstance(block.userData(),FoldTag):
                block.setUserData(None);block.setVisible(True);block.setLineCount(1)
            self.schedule();return
        if self.current not in self.folds:
            self.serial+=1;self.current=self.serial;self.folds[self.current]=Fold(self.current)
        block=start.block()
        if not block.isValid():block=doc.firstBlock()
        while block.isValid():
            if block.text():
                # Mixed command/output lines remain visible and never get a fold.
                fragment=block.begin();mixed=False
                while not fragment.atEnd():
                    f=fragment.fragment()
                    if f.isValid() and f.charFormat().property(0x100000+17) in ('echo','stderr','error','info'):
                        mixed=True;break
                    fragment+=1
                if not mixed:block.setUserData(FoldTag(self.current))
            block=block.next()
        self.schedule()
    def rebuild(self,preserve_scroll=False):
        if self.applying:return
        self.timer.stop();self.applying=True
        try:
            o=self.output;bar=o.verticalScrollBar();follow=not preserve_scroll and bar.value()>=bar.maximum()-3;scroll=bar.value()
            groups={};block=o.document().firstBlock()
            while block.isValid():
                data=block.userData()
                if isinstance(data,FoldTag):groups.setdefault(data.identity,[]).append(block)
                block=block.next()
            changed=False;has_selection=o.textCursor().hasSelection()
            for identity in list(self.folds):
                blocks=groups.get(identity,[])
                if not blocks:self.folds.pop(identity,None);continue
                f=self.folds[identity];f.header=blocks[0];f.count=len(blocks)
                collapse=(f.manual if f.manual is not None else self.enabled and f.count>=self.threshold)
                # Do not hide selected text while the user is copying it.
                if has_selection:collapse=f.collapsed
                f.collapsed=bool(collapse and f.count>=2)
                for i,b in enumerate(blocks):
                    visible=i==0 or not f.collapsed
                    if b.isVisible()!=visible:
                        b.setVisible(visible);b.setLineCount(1 if visible else 0);changed=True
            if changed:
                o.flow.finish();o.document().markContentsDirty(0,o.document().characterCount())
                o.document().documentLayout().documentSizeChanged.emit(o.document().documentLayout().documentSize())
                o.viewport().update()
                if follow and not has_selection:bar.setValue(bar.maximum())
                else:bar.setValue(min(scroll,bar.maximum()))
            self.gutter.update()
        finally:self.applying=False
    def toggle(self,identity):
        self.rebuild();fold=self.folds.get(identity)
        if fold:fold.manual=not fold.collapsed;self.rebuild(preserve_scroll=True)
    def expand_all(self):
        for fold in self.folds.values():fold.manual=False
        self.rebuild(preserve_scroll=True)
    def set_enabled(self,enabled):
        self.enabled=bool(enabled)
        for f in self.folds.values():f.manual=None
        self.rebuild(preserve_scroll=True)
    def reveal_cursor(self,cursor):
        fold=self.at(cursor.block())
        if fold and fold.collapsed:
            # Search may have selected hidden text; explicit reveal wins.
            fold.manual=False;fold.collapsed=False;self.rebuild();self.output.ensureCursorVisible()
    def reset(self):
        self.timer.stop();self.folds.clear();self.current=None;self.gutter.update()
