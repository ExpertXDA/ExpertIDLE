"""Read-only review surfaces: optional formatting and local Git history."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import difflib
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QSize, QRectF
from PySide6.QtGui import QTextCursor, QPainter, QColor, QPen, QLinearGradient, QFont, QFontMetricsF
from PySide6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPlainTextEdit, QSplitter, QListWidget, QListWidgetItem, QLineEdit, QStyledItemDelegate, QStyle)
from .design import C, Button, code_font, app_icon, icon, VectorMark
from .effects import Reveal
from .presentation import DiffHighlighter


class CommitDelegate(QStyledItemDelegate):
    """Timeline glyphs and elided text; accessible model content stays plain text."""
    def paint(self,painter,option,index):
        data=index.data(Qt.ItemDataRole.UserRole) or {}
        painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(option.rect).adjusted(2,2,-2,-2)
        selected=bool(option.state&QStyle.StateFlag.State_Selected)
        hovered=bool(option.state&QStyle.StateFlag.State_MouseOver)
        gradient=QLinearGradient(rect.topLeft(),rect.bottomRight())
        gradient.setColorAt(0,QColor(T('detail.243c50') if selected else T('detail.1b2739') if hovered else T('detail.151f2f')))
        gradient.setColorAt(1,QColor(T('detail.2d2944') if selected else T('detail.151b29')))
        painter.setPen(QPen(QColor(T('detail.4c728c') if selected else T('detail.293448')),1));painter.setBrush(gradient);painter.drawRoundedRect(rect,9,9)
        x=rect.left()+14;cy=rect.center().y()
        painter.setPen(QPen(QColor(T('detail.4a5470')),1));painter.drawLine(x,rect.top()+4,x,rect.bottom()-4)
        painter.setPen(QPen(QColor(C['cyan'] if selected else C['violet']),1.7));painter.setBrush(QColor(T('detail.172235')));painter.drawEllipse(QRectF(x-4,cy-4,8,8))
        font=QFont(option.font);font.setBold(True);painter.setFont(font);painter.setPen(QColor(C['white']))
        area=QRectF(x+17,rect.top()+9,max(0,rect.width()-44),23)
        painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,QFontMetricsF(font).elidedText(data.get('subject',''),Qt.TextElideMode.ElideRight,int(area.width())))
        font.setBold(False);font.setPointSizeF(max(8,font.pointSizeF()-1));painter.setFont(font);painter.setPen(QColor(C['muted']))
        meta=data.get('author','')+' · '+data.get('date','')[:10]+' · '+data.get('oid','')[:8]
        painter.drawText(area.translated(0,24),Qt.AlignmentFlag.AlignVCenter,QFontMetricsF(font).elidedText(meta,Qt.TextElideMode.ElideRight,int(area.width())))
        painter.restore()


class ReviewDialog(QDialog):
    def __init__(self, window, title, detail):
        super().__init__(window);self.window=window;self.motion=window.motion
        self.setWindowTitle(title+' · ExpertIDLE');self.setWindowIcon(app_icon())
        theme_styles(self, lambda: TSS('QDialog {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #1A2132,stop:1 #121623);border:1px solid #4B566F;} QLabel {background:transparent;}'))
        self.resize(1030,690);self.setMinimumSize(740,480)
        self.box=QVBoxLayout(self);self.box.setContentsMargins(22,18,22,16);self.box.setSpacing(13)
        head=QHBoxLayout();head.setSpacing(14);head.addWidget(VectorMark('git' if 'Git' in title else 'code',C['cyan'],34,self));text=QVBoxLayout();heading=QLabel(title);theme_styles(heading, lambda: 'font-size:21px;font-weight:600;color:' + C['white'])
        text.addWidget(heading);self.detail=QLabel(detail);self.detail.setTextFormat(Qt.TextFormat.PlainText);self.detail.setWordWrap(True);theme_styles(self.detail, lambda: 'color:' + C['muted']);text.addWidget(self.detail);head.addLayout(text,1)
        self.box.addLayout(head)
        self.accent_line=QWidget();self.accent_line.setFixedHeight(2);theme_styles(self.accent_line, lambda: TSS('background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #79DFFF,stop:0.55 #C8B6FF,stop:1 #FF99C8);'));self.box.addWidget(self.accent_line)
    def showEvent(self,event):
        super().showEvent(event)
        screen=self.screen().availableGeometry()
        self.resize(min(self.width(),screen.width()-30),min(self.height(),screen.height()-50))
        if not self.motion.reduced:Reveal(self,self.motion,160)
    def viewer(self):
        edit=QPlainTextEdit();edit.setReadOnly(True);edit.setFont(code_font(size=11));edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        theme_styles(edit, lambda: TSS('QPlainTextEdit {background:#101622;border:1px solid #303D54;border-radius:8px;padding:8px;}'))
        edit.setMaximumBlockCount(20000);edit.highlighter=DiffHighlighter(edit.document());return edit


class FormatPreview(ReviewDialog):
    def __init__(self,window,editor,result):
        super().__init__(window,'Предпросмотр форматирования',
            f"{result['tool'].title()} · {editor.model.title} · изменения только в открытом буфере")
        self.identity=editor.model.identity;self.revision=editor.revision;self.before=editor.toPlainText();self.after=result['text'];self.applied=False
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.diff=self.viewer()
        preview=result.get('diff')
        if preview is None:
            preview=''.join(difflib.unified_diff(self.before.splitlines(True),self.after.splitlines(True),fromfile='До форматирования',tofile='После форматирования')) if max(len(self.before),len(self.after))<50000 else 'Предпросмотр недоступен.'
        self.diff.setPlainText(preview+('\n… Предпросмотр сокращён до 300 000 символов.' if result.get('diff_limited') else ''))
        self.box.addWidget(self.diff,1)
        self.notice=QLabel('Файл на диске не изменится. Применение можно отменить одним Ctrl+Z.');self.notice.setWordWrap(True);theme_styles(self.notice, lambda: 'color:' + C['muted']);self.box.addWidget(self.notice)
        row=QHBoxLayout();row.addStretch();cancel=Button('Отмена',motion=self.motion);cancel.clicked.connect(self.reject);row.addWidget(cancel)
        self.apply_button=Button('Применить',glyph='check',tone='cyan',motion=self.motion);self.apply_button.primary=True;self.apply_button.clicked.connect(self.apply);row.addWidget(self.apply_button);self.box.addLayout(row)
    def apply(self):
        if self.applied:return
        editor=next((e for e in self.window.editors() if e.model.identity==self.identity),None)
        if not editor or editor.isReadOnly() or editor.revision!=self.revision or editor.toPlainText()!=self.before:
            self.notice.setText('Документ изменился или закрыт. Закройте предпросмотр и повторите форматирование.');theme_styles(self.notice, lambda: 'color:' + C['pink']);self.apply_button.setEnabled(False);return
        position=editor.textCursor().position();scroll=editor.verticalScrollBar().value()
        cursor=QTextCursor(editor.document());cursor.beginEditBlock();cursor.select(QTextCursor.SelectionType.Document);cursor.insertText(self.after);cursor.endEditBlock()
        cursor.setPosition(min(position,editor.document().characterCount()-1));editor.setTextCursor(cursor);editor.verticalScrollBar().setValue(scroll)
        self.applied=True;self.window.message('Форматирование применено. Ctrl+Z отменяет изменение.');self.accept()


class HistoryDialog(ReviewDialog):
    def __init__(self,window):
        super().__init__(window,'История Git','Локальные коммиты. Просмотр не изменяет файлы и текущую ветку.')
        self.scope=str(window.project);self.items=[];self.requests=set();self.detail_request=None;self.active=True;self.loading=False
        self.finished.connect(self.finished_review)
        top=QHBoxLayout();self.filter=QLineEdit();self.filter.setPlaceholderText('Найти коммит по сообщению, автору или хешу');self.filter.addAction(icon('search'),QLineEdit.ActionPosition.LeadingPosition);self.filter.textChanged.connect(self.filter_items);top.addWidget(self.filter,1)
        refresh=Button('',glyph='refresh',motion=self.motion);refresh.setToolTip('Обновить историю');refresh.clicked.connect(self.reload);top.addWidget(refresh);self.box.addLayout(top)
        split=QSplitter(Qt.Orientation.Horizontal);self.list=QListWidget();self.list.setSpacing(4);self.list.setWordWrap(False);self.list.setItemDelegate(CommitDelegate(self.list));self.list.setMouseTracking(True)
        theme_styles(self.list, lambda: TSS('QListWidget {background:#121925;border:1px solid #303D54;border-radius:9px;padding:6px;} QListWidget::item {padding:12px 9px;border-radius:7px;border-left:2px solid transparent;} QListWidget::item:selected {background:#27374C;border-left:2px solid #79DFFF;} QListWidget::item:hover {background:#202C40;}'))
        self.list.currentItemChanged.connect(lambda item,*_:self.select(item));split.addWidget(self.list)
        self.diff=self.viewer();self.diff.setPlaceholderText('Выберите коммит слева, чтобы просмотреть изменения.');split.addWidget(self.diff);split.setSizes([350,650]);self.box.addWidget(split,1)
        foot=QHBoxLayout();self.state=QLabel('');self.state.setTextFormat(Qt.TextFormat.PlainText);self.state.setWordWrap(True);theme_styles(self.state, lambda: 'color:' + C['muted']);foot.addWidget(self.state,1)
        self.more=Button('Загрузить ещё',small=True,motion=self.motion);self.more.clicked.connect(self.load);self.more.hide();foot.addWidget(self.more)
        close=Button('Закрыть',motion=self.motion);close.clicked.connect(self.reject);foot.addWidget(close);self.box.addLayout(foot)
    def finished_review(self,*_):
        self.active=False;self.requests.clear();self.detail_request=None
    def reload(self):
        self.items=[];self.list.clear();self.diff.clear();self.requests.clear();self.detail_request=None;self.loading=False;self.load()
    def load(self):
        if not self.active or self.loading:return
        self.loading=True;self.state.setText('Загрузка локальной истории…');self.more.setEnabled(False)
        request=self.window.submit_git('history',self.scope,prompt=False,offset=len(self.items))
        if request is None:
            self.loading=False;self.more.setEnabled(True);self.state.setText('Git не разрешён для текущего проекта.');return
        self.requests.add(request)
    def receive(self,result):
        if not self.active or result.get('scope')!=self.scope or str(self.window.project)!=self.scope:return
        if result['action']=='history':
            if result.get('id') not in self.requests:return
            self.requests.discard(result['id']);self.loading=False;self.more.setEnabled(True)
            if result.get('error'):self.state.setText(result['error']);self.more.hide();return
            self.items.extend(result.get('items',[]));self.render();self.more.setVisible(result.get('more',False))
            self.state.setText(f'Коммитов загружено: {len(self.items)}' if self.items else 'Коммитов пока нет.')
        else:
            if result.get('id')!=self.detail_request:return
            self.diff.setPlainText(result.get('error') or result.get('text',''))
    def render(self):
        selected=self.list.currentItem().data(Qt.ItemDataRole.UserRole)['oid'] if self.list.currentItem() else None
        self.list.blockSignals(True);self.list.clear()
        for data in self.items:
            text=data['subject']+'\n'+data['author']+'  ·  '+data['date'][:10]+'  ·  '+data['oid'][:8]
            item=QListWidgetItem(text);item.setData(Qt.ItemDataRole.UserRole,data);item.setToolTip(text);item.setSizeHint(QSize(300,72));self.list.addItem(item)
            if data['oid']==selected:self.list.setCurrentItem(item)
        self.list.blockSignals(False);self.filter_items()
        if selected is None and self.list.count():
            first=next((self.list.item(i) for i in range(self.list.count()) if not self.list.item(i).isHidden()),None)
            if first:self.list.setCurrentItem(first)
    def filter_items(self):
        needle=self.filter.text().casefold()
        for i in range(self.list.count()):
            item=self.list.item(i);data=item.data(Qt.ItemDataRole.UserRole)
            item.setHidden(needle not in (' '.join(data.values())).casefold())
    def select(self,item):
        if item is None or not self.active:return
        self.diff.setPlainText('Загрузка изменений…')
        self.detail_request=self.window.submit_git('commit_detail',self.scope,prompt=False,oid=item.data(Qt.ItemDataRole.UserRole)['oid'])
