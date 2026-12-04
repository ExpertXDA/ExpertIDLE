"""Shared visual vocabulary for empty states, diff colours and inspector badges."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt,QRectF,QEvent,QByteArray
from PySide6.QtGui import QColor,QPainter,QPen,QTextCharFormat,QSyntaxHighlighter,QFont,QFontMetricsF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget,QStyledItemDelegate,QStyle
from .design import C,svg


class EmptyState(QWidget):
    """An accessible, non-interactive surface; never impersonates real output."""
    def __init__(self,host,glyph,title,detail):
        super().__init__(host);self.host=host;self.title=title;self.detail=detail
        self.renderer=QSvgRenderer(QByteArray(svg(glyph,C['violet'])),self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName(title+'. '+detail);self.setGeometry(host.rect());host.installEventFilter(self)
    def eventFilter(self,obj,event):
        if obj is self.host and event.type()==QEvent.Type.Resize:self.setGeometry(obj.rect())
        return False
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        y=max(15,min(65,self.height()/2-55));x=self.width()/2-23
        painter.setPen(QPen(QColor(T('detail.344058')),1));painter.setBrush(QColor(T('detail.1c2334')));painter.drawRoundedRect(QRectF(x,y,46,46),13,13)
        self.renderer.render(painter,QRectF(x+12,y+12,22,22));painter.setPen(QColor(C['white']))
        font=self.font();font.setPointSizeF(max(9,font.pointSizeF()));painter.setFont(font)
        painter.drawText(QRectF(12,y+58,self.width()-24,26),Qt.AlignmentFlag.AlignCenter,self.title)
        painter.setPen(QColor(C['muted']));font.setPointSizeF(max(8,font.pointSizeF()-1));painter.setFont(font)
        painter.drawText(QRectF(18,y+87,self.width()-36,65),Qt.AlignmentFlag.AlignHCenter|Qt.AlignmentFlag.AlignTop|Qt.TextFlag.TextWordWrap,self.detail);painter.end()


class VariableDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        if index.column()!=2:return super().paint(painter,option,index)
        text=str(index.data() or '')
        if not text:return super().paint(painter,option,index)
        painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if option.state&QStyle.StateFlag.State_Selected:painter.fillRect(option.rect,QColor(T('detail.2b2c46')))
        font=QFont(option.font);font.setPointSizeF(max(8,font.pointSizeF()-1));painter.setFont(font)
        metrics=QFontMetricsF(font);width=min(option.rect.width()-5,metrics.horizontalAdvance(text)+12)
        rect=QRectF(option.rect.x()+2,option.rect.center().y()-10,max(0,width),20)
        painter.setPen(QPen(QColor(T('detail.354259')),1));painter.setBrush(QColor(T('detail.1b2738')));painter.drawRoundedRect(rect,5,5)
        painter.setPen(QColor(C['violet']));painter.drawText(rect.adjusted(4,0,-4,0),Qt.AlignmentFlag.AlignCenter,metrics.elidedText(text,Qt.TextElideMode.ElideRight,int(rect.width()-8)))
        painter.restore()


class DiffHighlighter(QSyntaxHighlighter):
    def __init__(self,document):
        super().__init__(document);self.formats={};self.refresh_theme()
    def refresh_theme(self):
        for kind,color,background in [('add',T('git.added'),T('detail.142b36')),('delete',T('git.deleted'),T('detail.321f32')),('section',T('git.modified'),T('detail.252439')),('header',C['muted'],None)]:
            fmt=QTextCharFormat();fmt.setForeground(QColor(color))
            if background:fmt.setBackground(QColor(background))
            self.formats[kind]=fmt
        self.rehighlight()
    def highlightBlock(self,text):
        kind='header' if text.startswith(('diff ','index ','---','+++')) else 'section' if text.startswith('@@') else 'add' if text.startswith('+') else 'delete' if text.startswith('-') else None
        if kind:self.setFormat(0,len(text),self.formats[kind])
