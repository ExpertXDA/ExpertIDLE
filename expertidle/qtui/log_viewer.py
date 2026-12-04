"""Bounded local log viewing. Plain text only; no subprocess/editor launch."""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPlainTextEdit,QLineEdit,QFileDialog,QApplication
from .design import Button,Switch,code_font,app_icon,Motion
from .theme_runtime import T,theme_styles
from ..storage import atomic_write
MAX_LOG_BYTES=256*1024


def read_tail(path:Path,limit=MAX_LOG_BYTES):
    with Path(path).open('rb') as stream:
        stream.seek(0,2);size=stream.tell();stream.seek(max(0,size-limit))
        raw=stream.read(limit)
    text=raw.decode('utf-8-sig',errors='replace').replace('\r\n','\n').replace('\r','\n')
    if size>limit:
        if '\n' in text:text=text.split('\n',1)[1]
        text='[Показан конец журнала, не более 256 КиБ]\n'+text
    return text


class LogViewer(QDialog):
    def __init__(self,path:Path,parent=None,motion=None):
        super().__init__(parent);self.path=Path(path);self.motion=motion or getattr(parent,'motion',None) or Motion()
        self._fingerprint=None;self.setWindowTitle('Журнал установки · ExpertIDLE');self.setWindowIcon(app_icon())
        self.resize(860,610);self.setMinimumSize(580,400)
        box=QVBoxLayout(self);box.setContentsMargins(22,18,22,18);box.setSpacing(12)
        heading=QLabel('Журнал установки');theme_styles(heading,lambda:'font-size:22px;font-weight:600;');box.addWidget(heading)
        path_label=QLabel(str(self.path));path_label.setWordWrap(True);path_label.setObjectName('subtitle');box.addWidget(path_label)
        row=QHBoxLayout();self.query=QLineEdit();self.query.setPlaceholderText('Поиск в журнале…');self.query.setAccessibleName('Поиск в журнале');row.addWidget(self.query,1)
        find=Button('Найти',glyph='search',motion=self.motion);find.clicked.connect(self.find_next);row.addWidget(find)
        self.pause=Switch('Пауза',self.motion);row.addWidget(self.pause);box.addLayout(row)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setFont(code_font(size=11));self.text.setMaximumBlockCount(16000)
        self.text.setAccessibleName('Содержимое журнала установки');box.addWidget(self.text,1)
        self.status=QLabel();self.status.setWordWrap(True);self.status.setObjectName('subtitle');box.addWidget(self.status)
        buttons=QHBoxLayout();buttons.addStretch(1)
        for label,glyph,callback in [('Копировать','file',self.copy),('Сохранить копию…','save',self.save_copy),('Закрыть','close',self.reject)]:
            b=Button(label,glyph=glyph,motion=self.motion);b.clicked.connect(callback);buttons.addWidget(b)
        box.addLayout(buttons);self.query.returnPressed.connect(self.find_next)
        self.timer=QTimer(self);self.timer.setInterval(750);self.timer.timeout.connect(self.refresh)
        self.refresh(force=True)
    def showEvent(self,event):super().showEvent(event);self.timer.start()
    def hideEvent(self,event):self.timer.stop();super().hideEvent(event)
    def refresh(self,*,force=False):
        if not force and (self.pause.isChecked() or self.text.textCursor().hasSelection()):return
        try:
            st=self.path.stat();fp=(st.st_size,st.st_mtime_ns)
            if not force and fp==self._fingerprint:return
            text=read_tail(self.path)
        except FileNotFoundError:self.status.setText('Журнал ещё не создан. Записи появятся после начала установки.');return
        except OSError as exc:self.status.setText('Не удалось прочитать журнал: '+str(exc));return
        bar=self.text.verticalScrollBar();follow=bar.value()>=bar.maximum()-3;position=bar.value()
        self.text.setPlainText(text)
        bar.setValue(bar.maximum() if follow else position)
        self._fingerprint=fp;self.status.setText('Только чтение · UTF-8 · Обновляется во время установки')
    def find_next(self):
        value=self.query.text()
        if not value:return
        if not self.text.find(value):
            self.text.moveCursor(QTextCursor.MoveOperation.Start)
            if not self.text.find(value):self.status.setText('Совпадений не найдено.')
    def copy(self):
        cursor=self.text.textCursor()
        QApplication.clipboard().setText(cursor.selectedText().replace('\u2029','\n') if cursor.hasSelection() else self.text.toPlainText())
    def save_copy(self):
        name,_=QFileDialog.getSaveFileName(self,'Сохранить копию журнала','ExpertIDLE-install.log','Журнал (*.log);;Текст (*.txt)')
        if name:
            try:atomic_write(Path(name),self.text.toPlainText().encode('utf-8'));self.status.setText('Копия сохранена.')
            except OSError as exc:self.status.setText('Не удалось сохранить копию: '+str(exc))
