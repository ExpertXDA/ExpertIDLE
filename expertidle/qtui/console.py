"""Interactive Python shell: editable draft, protected transcript and real worker I/O."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import json
import re
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QTimer, QRectF, QEvent
from PySide6.QtGui import QColor, QPainter, QTextCursor, QTextCharFormat, QTextDocument, QSyntaxHighlighter, QTextFormat
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QTextEdit, QFileDialog, QMenu, QApplication, QToolTip)
from .design import C, Button, code_font
from .editor import Highlighter, Completion
from .effects import MotionBand, SessionStatus, TrafficBand
from ..console_logic import enter_action, next_indent, align_clause, History, strip_prompts, bracket_pairs
from ..profile_json import JsonLimits, decode_json
from ..syntax import spans, python_offset, qt_offset
from ..storage import atomic_write

CONSOLE_JSON_LIMITS = JsonLimits(max_bytes=800000, max_depth=12, max_nodes=2048,
                                 max_string_bytes=800000)

class PromptGutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor); self.editor = editor
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    def paintEvent(self, event):
        e = self.editor
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(e.font()); p.setPen(QColor(T('shell.prompt')))
        block = e.firstVisibleBlock()
        top = e.blockBoundingGeometry(block).translated(e.contentOffset()).top()
        while block.isValid() and top < self.height():
            height = e.blockBoundingRect(block).height()
            prompt = ('›' if e.mode == 'input' else '>>>') if block.blockNumber() == 0 else '...'
            p.drawText(QRectF(0, top, self.width()-6, height), Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter, prompt)
            top += height; block = block.next()
        p.end()


class ConsoleInput(QPlainTextEdit):
    submitted = Signal(str)
    eofRequested = Signal()
    clearRequested = Signal()
    interruptRequested = Signal()
    assistRequested = Signal(str, int, str)
    historyRequested = Signal()
    findRequested = Signal()
    saveRequested = Signal()
    draftChanged = Signal()
    def __init__(self, parent=None, indent_width=4):
        super().__init__(parent)
        self.mode = 'ready'; self.indent_width = indent_width; self._source_cache = ''; self._pairs={}
        self.history_model = History(); self._assist_action = 'complete'
        self.setObjectName('console_input'); self.setFont(code_font(size=12))
        theme_styles(self,lambda:f"QPlainTextEdit#console_input {{background:{T('shell.input')};color:{T('shell.text')};border:1px solid {T('base.line')};border-radius:8px;}}")
        self.setPlaceholderText('Введите команду Python…')
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(' ')*self.indent_width)
        self.setViewportMargins(42, 0, 0, 0)
        self.gutter = PromptGutter(self)
        self.highlighter = Highlighter(self.document())
        self.completion = Completion(self)
        self.completion.chosen.connect(lambda item: self.insertPlainText(item.get('suffix', '')))
        self.highlight_timer = QTimer(self); self.highlight_timer.setSingleShot(True); self.highlight_timer.setInterval(50)
        self.highlight_timer.timeout.connect(self.highlight)
        self.textChanged.connect(self.changed);self.cursorPositionChanged.connect(self.update_matches)
        self.blockCountChanged.connect(self.adjust_height)
        self.updateRequest.connect(lambda *_: self.gutter.update())
        self.adjust_height()
    @property
    def history(self): return self.history_model.entries
    @property
    def index(self): return self.history_model.index
    def changed(self):
        source=self.toPlainText()
        if source==self._source_cache:return
        self._source_cache=source;self._pairs=bracket_pairs(source);self.update_matches()
        self.highlight_timer.start(); self.adjust_height(); self.gutter.update(); self.draftChanged.emit()
    def update_matches(self):
        source=self.toPlainText();position=python_offset(source,self.textCursor().position());selections=[]
        candidate=position if position<len(source) and source[position] in '()[]{}' else position-1
        if self.mode!='input' and candidate in self._pairs:
            for index in (candidate,self._pairs[candidate]):
                item=QTextEdit.ExtraSelection();item.cursor=QTextCursor(self.document());item.cursor.setPosition(qt_offset(source,index));item.cursor.movePosition(QTextCursor.MoveOperation.Right,QTextCursor.MoveMode.KeepAnchor)
                item.format.setBackground(QColor(T('detail.304b62')));item.format.setForeground(QColor(C['cyan']));selections.append(item)
        self.setExtraSelections(selections)
    def highlight(self):
        source = self.toPlainText()
        self.highlighter.set_spans(spans(source) if self.mode != 'input' else [], source)
    def adjust_height(self, *_):
        height = min(200, max(44, self.fontMetrics().lineSpacing()*self.blockCount()+18))
        self.setFixedHeight(height)
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.gutter.setGeometry(0, 1, 42, self.height()-2)
    def set_mode(self, mode):
        self.mode = mode
        self.setReadOnly(mode not in ('ready', 'offline', 'input'))
        self.setPlaceholderText('Ввод для input()…' if mode == 'input' else 'Выполняется…  Ctrl+C — прервать' if mode in ('busy','starting') else 'Введите команду Python…')
        self.highlight(); self.update_matches(); self.gutter.update()
    def load_draft(self, source):
        self.setPlainText(source); self.moveCursor(QTextCursor.MoveOperation.End); self.setFocus()
    def recall(self, direction):
        self.load_draft(self.history_model.move(direction, self.toPlainText()))
    def request_assist(self, action='complete'):
        if self.mode not in ('ready', 'offline'): return
        self._assist_action = action
        self.assistRequested.emit(self.toPlainText(), python_offset(self.toPlainText(), self.textCursor().position()), action)
    def receive_assist(self, response):
        if response.get('source') != self.toPlainText() or response.get('cursor') != python_offset(self.toPlainText(), self.textCursor().position()):
            return
        if self._assist_action == 'tip':
            if response.get('tip'):
                QToolTip.showText(self.viewport().mapToGlobal(self.cursorRect().bottomRight()), response['tip'], self)
        else:
            self.completion.show_items(response.get('items', []))
    def perform_enter(self, force=False, newline=False):
        if self.isReadOnly(): return
        source = self.toPlainText()
        if self.mode == 'input':
            self.clear(); self.submitted.emit(source); return
        cursor = self.textCursor()
        if newline or (not force and cursor.position() != self.document().characterCount()-1):
            prefix = source[:python_offset(source, cursor.position())]
            cursor.insertText('\n'+next_indent(prefix, self.indent_width)); self.setTextCursor(cursor); return
        action = enter_action(source, self.indent_width, force=force)
        if action.submit:
            self.history_model.add(action.source)
            self.clear(); self.submitted.emit(action.source)
        else:
            # Keep a whole block editable until the final empty line / Ctrl+Enter.
            cursor.beginEditBlock()
            if action.source != source:
                cursor.select(QTextCursor.SelectionType.Document); cursor.insertText(action.source)
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText('\n'+action.indent); cursor.endEditBlock(); self.setTextCursor(cursor)
    def indent(self, backwards=False):
        cursor = self.textCursor(); cursor.beginEditBlock()
        if cursor.hasSelection():
            start = self.document().findBlock(cursor.selectionStart())
            end = self.document().findBlock(cursor.selectionEnd())
            if end.position() == cursor.selectionEnd() and end != start: end = end.previous()
            line = start
            while line.isValid():
                edit = QTextCursor(line)
                if backwards:
                    n = min(self.indent_width, len(line.text())-len(line.text().lstrip(' ')))
                    edit.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n); edit.removeSelectedText()
                else: edit.insertText(' '*self.indent_width)
                if line == end: break
                line = line.next()
        elif backwards:
            block = cursor.block(); n = min(self.indent_width, len(block.text())-len(block.text().lstrip(' ')))
            edit = QTextCursor(block); edit.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n); edit.removeSelectedText()
        else:
            column = python_offset(cursor.block().text(), cursor.positionInBlock())
            cursor.insertText(' '*(self.indent_width-column%self.indent_width))
        cursor.endEditBlock(); self.setTextCursor(cursor)
    def insertFromMimeData(self, source):
        if self.isReadOnly():return
        if source.hasText():
            text = source.text().replace('\r\n','\n').replace('\r','\n')
            if self.mode != 'input': text = strip_prompts(text)
            self.insertPlainText(text)  # Pasting is never an implicit execution.
        else: super().insertFromMimeData(source)
    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            if (ctrl and event.key() in (Qt.Key.Key_C,Qt.Key.Key_D,Qt.Key.Key_L,Qt.Key.Key_R,Qt.Key.Key_F,Qt.Key.Key_S,Qt.Key.Key_Space,Qt.Key.Key_Return)) or (alt and event.key() in (Qt.Key.Key_P,Qt.Key.Key_N)):
                event.accept(); return True
        return super().event(event)
    def keyPressEvent(self, event):
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        key = event.key()
        if ctrl and key == Qt.Key.Key_C and not self.textCursor().hasSelection():
            if self.mode in ('ready','offline'): self.clear()
            self.interruptRequested.emit(); return
        if ctrl and key == Qt.Key.Key_D: self.eofRequested.emit(); return
        if ctrl and key == Qt.Key.Key_L: self.clearRequested.emit(); return
        if ctrl and key == Qt.Key.Key_F: self.findRequested.emit(); return
        if ctrl and key == Qt.Key.Key_S: self.saveRequested.emit(); return
        if ctrl and key == Qt.Key.Key_R: self.historyRequested.emit(); return
        if ctrl and key == Qt.Key.Key_Space: self.request_assist(); return
        if self.isReadOnly(): super().keyPressEvent(event); return
        if self.mode != 'input':
            if (alt and key in (Qt.Key.Key_P, Qt.Key.Key_N)) or (ctrl and key in (Qt.Key.Key_Up, Qt.Key.Key_Down)):
                self.recall(-1 if key in (Qt.Key.Key_P,Qt.Key.Key_Up) else 1); return
            if not event.modifiers() and key in (Qt.Key.Key_Up,Qt.Key.Key_Down):
                c = self.textCursor()
                if (key == Qt.Key.Key_Up and c.blockNumber() == 0) or (key == Qt.Key.Key_Down and c.blockNumber() == self.blockCount()-1):
                    self.recall(-1 if key == Qt.Key.Key_Up else 1); return
            if key in (Qt.Key.Key_Tab,Qt.Key.Key_Backtab):
                prefix=self.toPlainText()[:python_offset(self.toPlainText(),self.textCursor().position())]
                if key==Qt.Key.Key_Tab and not shift and not self.textCursor().hasSelection() and re.search(r'[\w.]$',prefix):self.request_assist();return
                self.indent(shift or key == Qt.Key.Key_Backtab); return
            if key == Qt.Key.Key_Backspace and not self.textCursor().hasSelection():
                c = self.textCursor(); prefix = c.block().text()[:python_offset(c.block().text(), c.positionInBlock())]
                if prefix and not prefix.strip():
                    n = (len(prefix)-1)%self.indent_width+1
                    c.movePosition(QTextCursor.MoveOperation.Left,QTextCursor.MoveMode.KeepAnchor,n); c.removeSelectedText(); return
        if key in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            self.perform_enter(force=ctrl, newline=shift); return
        super().keyPressEvent(event)
        if self.mode != 'input':
            if event.text() == ':':
                source = self.toPlainText()
                if self.textCursor().position() == self.document().characterCount()-1:
                    aligned = align_clause(source, self.indent_width)
                    if aligned != source:
                        c=self.textCursor(); c.beginEditBlock(); c.select(QTextCursor.SelectionType.Document); c.insertText(aligned); c.endEditBlock(); self.setTextCursor(c)
            elif event.text() == '.': self.request_assist()
            elif event.text() == '(': self.request_assist('tip')


class OutputTheme(QSyntaxHighlighter):
    def __init__(self,document,owner=None):
        super().__init__(document);self.owner=owner
    def highlightBlock(self,text):
        block=self.currentBlock();it=block.begin()
        while not it.atEnd():
            fragment=it.fragment()
            if fragment.isValid():
                fmt=fragment.charFormat();kind=fmt.property(QTextFormat.Property.UserProperty+17)
                token='shell.error' if kind in ('stderr','error') else 'shell.prompt' if kind=='info' else 'base.muted' if kind=='echo' else 'shell.text'
                shade=QColor(T(token))
                flow=getattr(self.owner,'flow',None)
                if flow and not self.owner.textCursor().hasSelection():
                    from .design import blend
                    shade=blend(T('shell.background'),shade,flow.factor(block.blockNumber()))
                fmt.setForeground(shade);self.setFormat(fragment.position()-block.position(),fragment.length(),fmt)
            it+=1
    def refresh_theme(self):self.rehighlight()

class Output(QPlainTextEdit):
    recallRequested=Signal(str)
    location = Signal(str,int)
    findRequested = Signal()
    saveRequested = Signal()
    interruptRequested = Signal()
    clearRequested = Signal()
    outputReceived = Signal(str)
    def __init__(self, parent=None, motion=None):
        super().__init__(parent); self.setReadOnly(True); self.setFont(code_font(size=12)); self.setMaximumBlockCount(8000)
        self.setObjectName('console_output'); self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        from .living import OutputFlow
        self.flow=OutputFlow(self,motion)
        self.highlighter=OutputTheme(self.document(),self)
        self.selectionChanged.connect(self.flow.finish)
        theme_styles(self,lambda:f"QPlainTextEdit {{background:{T('shell.background')};color:{T('shell.text')};}}")
        from .output_folding import OutputFolding
        self.folding=OutputFolding(self)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'folding'):self.folding.geometry()
    def clear(self):
        if hasattr(self,'folding'):self.folding.reset()
        super().clear()
    def find(self,*args):
        found=super().find(*args)
        if found:self.folding.reveal_cursor(self.textCursor())
        return found
    def append(self, text, kind='stdout'):
        self.flow.finish()
        start_cursor=QTextCursor(self.document());start_cursor.movePosition(QTextCursor.MoveOperation.End);start_cursor.setKeepPositionOnInsert(True)
        if '\r' in text.replace('\r\n','') or '\b' in text:self.folding.expand_all()
        start_block=self.document().blockCount()-1
        previous_count=self.document().blockCount()
        bar=self.verticalScrollBar(); follow=bar.value() >= bar.maximum()-3
        cursor=QTextCursor(self.document()); cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt=QTextCharFormat(); fmt.setForeground(QColor(C['pink'] if kind in ('stderr','error') else C['cyan'] if kind=='info' else T('detail.c0c7dd') if kind=='echo' else C['white']))
        fmt.setProperty(QTextFormat.Property.UserProperty+17,kind)
        # Carriage return progress output updates the current line, not the UI.
        text=text.replace('\r\n','\n')
        for part in re.split(r'(\r|\b)',text):
            if part=='\r':
                cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,QTextCursor.MoveMode.KeepAnchor); cursor.removeSelectedText()
            elif part=='\b':
                if cursor.positionInBlock(): cursor.deletePreviousChar()
            else: cursor.insertText(part,fmt)
        if self.document().characterCount()>800000:
            trim=QTextCursor(self.document()); trim.setPosition(0); trim.setPosition(200000,QTextCursor.MoveMode.KeepAnchor); trim.removeSelectedText()
        if follow: bar.setValue(bar.maximum())
        stable=follow and '\r' not in text and '\b' not in text and previous_count+text.count('\n')<self.maximumBlockCount()
        self.flow.notify(range(max(0,start_block),self.document().blockCount()),text,stable=stable)
        self.folding.append(kind,start_cursor)
        if text and not text.isspace() and kind!='echo':self.outputReceived.emit(kind)
    def mouseDoubleClickEvent(self,event):
        line=self.cursorForPosition(event.position().toPoint()).block().text()
        match=re.search(r'File "(.+?)", line (\d+)',line)
        if match: self.location.emit(match.group(1),int(match.group(2)))
        else: super().mouseDoubleClickEvent(event)
    def event(self,event):
        if event.type()==QEvent.Type.ShortcutOverride and event.modifiers()&Qt.KeyboardModifier.ControlModifier and event.key() in (Qt.Key.Key_F,Qt.Key.Key_S,Qt.Key.Key_L,Qt.Key.Key_C):
            event.accept(); return True
        return super().event(event)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and self.textCursor().hasSelection():
            self.recallRequested.emit(strip_prompts(self.textCursor().selectedText().replace('\u2029','\n')));return
        if event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            if event.key()==Qt.Key.Key_F: self.findRequested.emit(); return
            if event.key()==Qt.Key.Key_S: self.saveRequested.emit(); return
            if event.key()==Qt.Key.Key_L: self.clearRequested.emit(); return
            if event.key()==Qt.Key.Key_C and not self.textCursor().hasSelection(): self.interruptRequested.emit(); return
        super().keyPressEvent(event)
    def contextMenuEvent(self,event):
        menu=self.createStandardContextMenu(); menu.addSeparator()
        clean=menu.addAction('Копировать без приглашений >>>'); clean.setEnabled(self.textCursor().hasSelection())
        recall=menu.addAction('Редактировать выделение в консоли');recall.setEnabled(self.textCursor().hasSelection())
        fold=self.folding.at(self.cursorForPosition(event.pos()).block())
        squeeze=menu.addAction('Развернуть блок' if fold and fold.collapsed else 'Свернуть блок');squeeze.setEnabled(bool(fold and fold.count>1))
        expand=menu.addAction('Развернуть весь вывод')
        save=menu.addAction('Сохранить вывод…'); find=menu.addAction('Найти…'); clear=menu.addAction('Очистить консоль')
        action=menu.exec(event.globalPos())
        if action is clean: QApplication.clipboard().setText(strip_prompts(self.textCursor().selectedText().replace('\u2029','\n')))
        elif action is recall:self.recallRequested.emit(strip_prompts(self.textCursor().selectedText().replace('\u2029','\n')))
        elif action is squeeze and fold:self.folding.toggle(fold.identity)
        elif action is expand:self.folding.expand_all()
        elif action is save: self.saveRequested.emit()
        elif action is find: self.findRequested.emit()
        elif action is clear: self.clearRequested.emit()
        menu.deleteLater()


class Console(QWidget):
    submitted=Signal(str); eofRequested=Signal(); restartRequested=Signal(); interruptRequested=Signal(); assistRequested=Signal(str,int,str)
    def __init__(self,motion,parent=None,settings=None):
        super().__init__(parent); self.motion=motion; self.settings=settings; self.session_path=None
        if settings: self.session_path=settings.directory/'console-session.json'
        box=QVBoxLayout(self); box.setContentsMargins(12,6,12,10); box.setSpacing(5)
        row=QHBoxLayout(); row.setSpacing(5)
        self.status=QLabel('Python'); self.status.setObjectName('section'); row.addWidget(self.status)
        self.state=SessionStatus(motion,'console_state');self.state.setObjectName('shell_state')
        self.state.setContentsMargins(15,0,0,0);row.addWidget(self.state);row.addStretch()
        for glyph,tip,callback in [
            ('search','Найти в консоли · Ctrl+F',self.show_find),
            ('clock','История команд · Ctrl+R',self.show_history),
            ('save','Сохранить вывод… · Ctrl+S',self.save_transcript),
            ('trash','Очистить консоль · Ctrl+L',lambda:self.output.clear()),
            ('stop','Прервать выполнение · Ctrl+C',self.interruptRequested.emit),
            ('refresh','Перезапустить консоль · F6',self.restartRequested.emit)]:
            b=Button('',glyph=glyph,motion=motion,small=True,tone='pink' if glyph=='stop' else None); b.flat=True; b.setToolTip(tip);b.setAccessibleName(tip); b.clicked.connect(callback); row.addWidget(b)
        box.addLayout(row)
        self.find=QLineEdit(); self.find.setPlaceholderText('Найти в выводе консоли…  Enter: далее, Esc: закрыть'); self.find.hide(); self.find.returnPressed.connect(self.find_next); self.find.installEventFilter(self); box.addWidget(self.find)
        self.output_band=TrafficBand(motion,'console_output');box.addWidget(self.output_band)
        self.output=Output(motion=motion); box.addWidget(self.output,1)
        self.output.outputReceived.connect(self.output_arrived)
        self.squeeze_button=Button('',glyph='layers',motion=motion,small=True);self.squeeze_button.flat=True
        self.squeeze_button.setCheckable(True);self.squeeze_button.setChecked(settings.data.get('console_squeeze',True) if settings else True)
        self.squeeze_button.setToolTip('Автоматически сворачивать длинный вывод. Стрелка слева раскрывает блок; поиск и сохранение видят весь текст.')
        self.output.folding.set_enabled(self.squeeze_button.isChecked())
        def squeeze_changed(value):
            self.output.folding.set_enabled(value)
            if self.settings:self.settings.data['console_squeeze']=bool(value);self.settings.save()
        self.squeeze_button.toggled.connect(squeeze_changed);row.insertWidget(2,self.squeeze_button)
        bottom=QHBoxLayout(); bottom.setContentsMargins(0,0,0,0); bottom.setSpacing(7)
        self.input=ConsoleInput(indent_width=settings.data.get('indent_width',4) if settings else 4); bottom.addWidget(self.input,1)
        self.send_button=Button('',glyph='send',tone='cyan',motion=motion,small=True); self.send_button.setToolTip('Выполнить блок · Ctrl+Enter'); self.send_button.clicked.connect(self.submit); bottom.addWidget(self.send_button,0,Qt.AlignmentFlag.AlignBottom)
        box.addLayout(bottom)
        self.command_band=MotionBand(motion,'console_submit',410);box.addWidget(self.command_band)
        self.input.submitted.connect(self.forward_command); self.input.eofRequested.connect(self.eofRequested.emit)
        self.input.assistRequested.connect(self.assistRequested.emit)
        for origin in (self.input,self.output):
            origin.clearRequested.connect(self.output.clear); origin.findRequested.connect(self.show_find); origin.saveRequested.connect(self.save_transcript); origin.interruptRequested.connect(self.interruptRequested.emit)
        self.output.recallRequested.connect(lambda text:self.input.load_draft(text) if self.input.mode in ('ready','offline') else None)
        self.input.historyRequested.connect(self.show_history)
        self.persist_timer=QTimer(self); self.persist_timer.setSingleShot(True); self.persist_timer.setInterval(650); self.persist_timer.timeout.connect(self.save_session)
        self.input.draftChanged.connect(self.schedule_save)
        self.restore_session()
    def submit(self): self.input.perform_enter(force=True)
    def forward_command(self,source):
        self.command_band.accent='base.pink' if self.input.mode=='input' else 'base.cyan'
        self.command_band.play()
        self.submitted.emit(source)
    def output_arrived(self,kind):
        self.output_band.arrived('base.pink' if kind in ('stderr','error') else 'base.cyan')
    def set_state(self,state):
        self.input.set_mode(state); self.send_button.setEnabled(state in ('ready','offline','input'))
        self.state.set_state(state,{'ready':'Готово','offline':'Не запущен','busy':'Выполняется','input':'Ожидание ввода','starting':'Запуск…'}.get(state,state))
        self.state.setProperty('running',state=='busy'); self.state.style().unpolish(self.state); self.state.style().polish(self.state)
    def echo(self,source):
        lines=source.rstrip('\n').split('\n')
        if self.output.document().lastBlock().length()>1:self.output.append('\n','echo')
        self.output.append('\n'.join(('>>> ' if i==0 else '... ')+line for i,line in enumerate(lines))+'\n','echo')
    def show_find(self): self.find.show(); self.find.setFocus(); self.find.selectAll()
    def find_next(self):
        if not self.output.find(self.find.text()):
            self.output.moveCursor(QTextCursor.MoveOperation.Start); self.output.find(self.find.text())
    def eventFilter(self,obj,event):
        if obj is self.find and event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
            self.find.hide(); self.input.setFocus(); return True
        return super().eventFilter(obj,event)
    def show_history(self):
        from .panes import Palette
        entries=[(text.split('\n')[0][:100]+(' …' if '\n' in text else ''),text,lambda t=text:self.input.load_draft(t)) for text in reversed(self.input.history)]
        dialog=Palette(self.window(),self.motion,'История команд',entries)
        dialog.search.setPlaceholderText('Найти команду в истории…'); dialog.exec(); dialog.deleteLater()
    def save_transcript(self):
        path,_=QFileDialog.getSaveFileName(self,'Сохранить вывод консоли','console.txt','Текст (*.txt);;Все файлы (*)')
        if path:
            try: atomic_write(Path(path),self.output.toPlainText().encode('utf-8'))
            except OSError as exc:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.critical(self,'Не удалось сохранить вывод',str(exc))
    def schedule_save(self):
        # Never persist raw input(), passwords or live debugger input as history.
        if self.input.mode != 'input': self.persist_timer.start()
    def save_session(self):
        if not self.session_path: return
        try:
            entries=[]; size=0
            for value in reversed(self.input.history):
                size+=len(value.encode('utf-8'))
                if size>256000: break
                entries.append(value)
            draft=self.input.toPlainText() if self.input.mode in ('ready','offline') else ''
            payload = json.dumps({'schema':1,'history':list(reversed(entries)),'draft':draft[:200000]},ensure_ascii=False).encode('utf-8')
            self.settings.profile.atomic_write(self.session_path.name, payload)
        except OSError:
            self.state.setToolTip('Историю не удалось сохранить на диск. Текущий ввод остаётся в окне.')
    def restore_session(self):
        if not self.session_path: return
        try:
            raw = self.settings.profile.read_bytes(self.session_path.name, CONSOLE_JSON_LIMITS.max_bytes)
            data = decode_json(raw, CONSOLE_JSON_LIMITS)
            if type(data) is not dict or data.get('schema') != 1:raise ValueError('Invalid console session.')
            history=data.get('history',[]);draft=data.get('draft','')
            if (type(history) is not list or len(history)>300 or
                    any(type(value) is not str for value in history) or
                    sum(len(value.encode('utf-8')) for value in history)>256000 or
                    type(draft) is not str or len(draft)>200000):
                raise ValueError('Invalid console session.')
            self.input.history_model=History(history)
            self.input.load_draft(draft)
        except FileNotFoundError: pass
        except ValueError:
            try: self.settings.profile.quarantine(self.session_path.name)
            except (OSError,ValueError): pass
        except OSError: pass
    def shutdown(self):
        self.persist_timer.stop(); self.save_session(); self.input.highlight_timer.stop(); self.input.completion.hide(); self.output.folding.timer.stop()
