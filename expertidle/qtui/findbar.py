"""Inline search with finite reveal, match count, safe replacements and regex isolation."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QLineEdit, QLabel, QGraphicsOpacityEffect
from .design import Button, C, icon
from ..workbench import search_text, qt_ranges
from ..syntax import python_offset


class FindBar(QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.window=window;self.motion=window.motion;self.matches=[];self.current=-1
        self.editor_identity=None;self.revision=-1;self.pending=None;self.serial=0
        self.limited=False;self.bound_editor=None;self.search_signature=None
        self._replace_effect=None
        self.setObjectName('find_panel')
        theme_styles(self, lambda: TSS('QFrame#find_panel {background:#1A2132;border:1px solid #36435D;border-radius:10px;} QLineEdit {background:#101824;border:1px solid #35445F;border-radius:6px;padding:6px;}'))
        self.box=QVBoxLayout(self);self.box.setContentsMargins(10,7,10,7);self.box.setSpacing(5)
        row=QHBoxLayout();row.setSpacing(5);self.box.addLayout(row);self.search_row=row;self.compact=False
        self.expand_button=Button('',glyph='down',small=True,motion=self.motion);self.expand_button.flat=True
        self.expand_button.setCheckable(True);self.expand_button.setToolTip('Показать замену · Ctrl+H');row.addWidget(self.expand_button)
        self.query=QLineEdit();self.query.setPlaceholderText('Найти в файле');self.query.setAccessibleName('Найти в файле');self.query.addAction(icon('search'),QLineEdit.ActionPosition.LeadingPosition);row.addWidget(self.query,1)
        self.tools_row=QFrame();tools=QHBoxLayout(self.tools_row);tools.setContentsMargins(0,0,0,0);tools.setSpacing(5);row.addWidget(self.tools_row)
        self.count=QLabel('');self.count.setMinimumWidth(68);self.count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_styles(self.count,lambda:f"color:{T('base.muted')};background:{T('base.panel')};"
                     f"border:1px solid {T('base.line')};border-radius:5px;padding:4px 6px;")
        tools.addWidget(self.count)
        self.case=self.toggle('Aa','Учитывать регистр');self.word=self.toggle('Ab','Слово целиком');self.regex=self.toggle('.*','Регулярное выражение')
        for b in (self.case,self.word,self.regex):tools.addWidget(b)
        prev=Button('',glyph='out',small=True,motion=self.motion);prev.flat=True;prev.setToolTip('Предыдущее совпадение · Shift+Enter');prev.clicked.connect(lambda:self.navigate(True));tools.addWidget(prev)
        next_=Button('',glyph='into',small=True,motion=self.motion);next_.flat=True;next_.setToolTip('Следующее совпадение · Enter');next_.clicked.connect(self.navigate);tools.addWidget(next_)
        close=Button('',glyph='close',small=True,motion=self.motion);close.flat=True;close.setToolTip('Закрыть поиск · Esc');close.clicked.connect(self.dismiss);row.addWidget(close)
        self.replace_row=QFrame();rr=QHBoxLayout(self.replace_row);rr.setContentsMargins(37,0,0,0);rr.setSpacing(6)
        self.replacement=QLineEdit();self.replacement.setPlaceholderText('Заменить на');self.replacement.setAccessibleName('Заменить на');rr.addWidget(self.replacement,1)
        self.one=Button('Заменить',small=True,motion=self.motion);self.one.clicked.connect(self.replace_current);rr.addWidget(self.one)
        self.all=Button('Заменить всё',tone='violet',small=True,motion=self.motion);self.all.clicked.connect(self.replace_all);rr.addWidget(self.all)
        self.box.addWidget(self.replace_row);self.replace_row.hide()
        self.info=QLabel('');self.info.setWordWrap(True);self.info.setTextFormat(Qt.TextFormat.PlainText);theme_styles(self.info, lambda: 'color:' + C['pink']);self.info.hide();self.box.addWidget(self.info)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(160);self.timer.timeout.connect(self.refresh)
        self.query.textChanged.connect(self.queue_refresh);self.query.returnPressed.connect(self.navigate)
        self.expand_button.toggled.connect(self.set_replace)
        for item in (self.query,self.replacement):item.installEventFilter(self)
        self.hide()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        compact=self.width()<640
        if compact!=self.compact:
            self.compact=compact
            if compact:
                self.search_row.removeWidget(self.tools_row);self.box.insertWidget(1,self.tools_row)
            else:
                self.box.removeWidget(self.tools_row);self.search_row.insertWidget(2,self.tools_row)
            self.tools_row.show()
    def toggle(self,text,tip):
        button=Button(text,small=True,motion=self.motion);button.setCheckable(True);button.setFixedWidth(max(40,button.sizeHint().width()));button.flat=True;button.setToolTip(tip);button.toggled.connect(self.queue_refresh);return button
    def options(self):return {'case':self.case.isChecked(),'whole':self.word.isChecked(),'regex':self.regex.isChecked()}
    def signature(self):return (self.query.text(),self.case.isChecked(),self.word.isChecked(),self.regex.isChecked())
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.KeyPress:
            if event.key()==Qt.Key.Key_Escape:self.dismiss();return True
            if obj is self.query and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and event.modifiers()&Qt.KeyboardModifier.ShiftModifier:self.navigate(True);return True
        return super().eventFilter(obj,event)
    def set_replace(self,value):
        opening=value and self.replace_row.isHidden()
        self.replace_row.setVisible(value);self.expand_button.setChecked(value)
        self.setMaximumHeight(16777215);self.adjustSize()
        if not value:self.stop_replace_reveal()
        if opening and self.isVisible() and self.motion.strength() and self.motion.enabled('search_replace') and not self.motion.suspended:
            if self._replace_effect is None:
                self._replace_effect=QGraphicsOpacityEffect(self.replace_row)
                self._replace_effect.motion_effect='search_replace'
                self.replace_row.setGraphicsEffect(self._replace_effect)
            self._replace_effect.setOpacity(.64);self._replace_effect.setEnabled(True)
            animation=self.motion.animate(self._replace_effect,b'opacity',1.,190)
            if animation:animation.finished.connect(self.stop_replace_reveal)
            else:self.stop_replace_reveal()
    def stop_replace_reveal(self):
        if self._replace_effect is not None:
            self.motion.cancel(self._replace_effect,b'opacity')
            self._replace_effect.setEnabled(False)
    def open(self,replace=False):
        self.serial+=1;self.motion.cancel(self,b'maximumHeight');self.setMaximumHeight(16777215)
        self.set_replace(replace);self.show();self.bind()
        editor=self.window.editor()
        if editor and editor.textCursor().hasSelection():
            text=editor.textCursor().selectedText()
            if '\u2029' not in text and len(text)<256:self.query.setText(text)
        self.refresh();target=self.sizeHint().height();self.setMaximumHeight(0)
        animation=self.motion.animate(self,b'maximumHeight',target,170)
        if animation:animation.finished.connect(lambda:self.setMaximumHeight(16777215))
        else:self.setMaximumHeight(16777215)
        self.query.setFocus();self.query.selectAll()
    def dismiss(self):
        self.serial+=1;serial=self.serial;self.timer.stop();self.pending=None;self.clear_highlights()
        self.setMaximumHeight(self.height())
        animation=self.motion.animate(self,b'maximumHeight',0,130)
        def finish():
            if serial==self.serial:self.hide();self.setMaximumHeight(16777215)
        if animation:animation.finished.connect(finish)
        else:finish()
        editor=self.window.editor()
        if editor:editor.setFocus()
    def hideEvent(self,event):
        self.timer.stop();self.pending=None;self.clear_highlights();self.stop_replace_reveal();super().hideEvent(event)
    def clear_highlights(self):
        for editor in self.window.editors():editor.set_search_ranges([])
    def bind(self):
        if self.bound_editor is not self.window.editor():
            self.clear_highlights();self.bound_editor=self.window.editor();self.pending=None
            self.matches=[];self.current=-1
    def queue_refresh(self,*_):
        self.pending=None
        if self.search_signature!=self.signature():
            self.matches=[];self.current=-1;self.count.setText('');self.clear_highlights()
        if self.isVisible():self.timer.start()
    def document_changed(self,editor):
        if editor is self.window.editor():
            self.pending=None;editor.set_search_ranges([]);self.queue_refresh()
    def active_changed(self):
        self.bind()
        if self.isVisible():self.refresh()
    def refresh(self):
        self.timer.stop();self.bind();self.search_signature=self.signature();editor=self.window.editor()
        if editor is None:return
        self.info.hide();self.editor_identity=editor.model.identity;self.revision=editor.revision
        data={'source':editor.toPlainText(),'needle':self.query.text(),'options':self.options(),'editor':editor.model.identity,'revision':editor.revision}
        self.matches=[];self.pending=None;editor.set_search_ranges([])
        if self.regex.isChecked() and data['needle']:
            self.count.setText('Поиск…')
            try:self.pending=self.window.workbench.submit('search',**data)
            except RuntimeError as exc:self.show_error(str(exc))
        else:
            try:self.receive(dict(search_text(data['source'],data['needle'],**data['options']),**data))
            except Exception as exc:self.show_error(str(exc))
    def receive(self,result):
        editor=self.window.editor()
        if not editor or result.get('editor')!=editor.model.identity or result.get('revision')!=editor.revision:return False
        if result.get('id') is not None and result['id']!=self.pending:return False
        if result.get('needle')!=self.query.text():return False
        if result.get('error'):self.show_error(result['error']);return True
        self.pending=None;self.info.hide();self.limited=result.get('limited',False)
        self.matches=result.get('matches',[]);self.editor_identity=editor.model.identity;self.revision=editor.revision
        spec={'needle':self.query.text(),**self.options()} if self.limited and self.isVisible() else None
        editor.set_search_ranges(qt_ranges(editor.toPlainText(),self.matches) if self.isVisible() else [],search_spec=spec)
        self.update_count()
        if result.get('action')=='replace' and 'text' in result:
            if editor.isReadOnly():self.show_error('Редактор доступен только для чтения. Замена отменена.');return True
            self.apply(result['text']);self.window.message(f"Заменено совпадений: {result.get('replaced',result.get('count',0))}.")
        elif result.get('action')=='replace' and self.limited:self.show_error('Больше 5000 совпадений. Уточните поиск; частичная замена не выполняется.')
        return True
    def show_error(self,message):
        self.pending=None;self.matches=[];self.count.setText('—');self.info.setText(str(message));self.info.show();self.setMaximumHeight(16777215)
    def update_count(self):
        editor=self.window.editor()
        if not self.matches:self.current=-1;self.count.setText('0 из 0' if self.query.text() else '');return
        start=python_offset(editor.toPlainText(),editor.textCursor().selectionStart())
        self.current=next((i for i,(a,b) in enumerate(self.matches) if a==start),-1)
        self.count.setText((f'{self.current+1} из {len(self.matches)}' if self.current>=0 else f'{len(self.matches)} найдено')+('+' if self.limited else ''))
    def navigate(self,backward=False):
        editor=self.window.editor()
        if not editor:return
        if self.revision!=editor.revision or self.editor_identity!=editor.model.identity or self.search_signature!=self.signature():self.refresh()
        if self.pending or not self.matches:return
        position=python_offset(editor.toPlainText(),editor.textCursor().selectionStart() if backward else editor.textCursor().selectionEnd())
        if backward:
            indexes=[i for i,(a,b) in enumerate(self.matches) if a<position];index=indexes[-1] if indexes else len(self.matches)-1
        else:
            indexes=[i for i,(a,b) in enumerate(self.matches) if a>=position and not (a==b==position and i==self.current)]
            index=indexes[0] if indexes else 0
        a,b=qt_ranges(editor.toPlainText(),[self.matches[index]])[0]
        cursor=QTextCursor(editor.document());cursor.setPosition(a);cursor.setPosition(b,QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor);editor.ensureCursorVisible();self.current=index;self.update_count()
        from .interactions import feedback
        feedback(editor,'find')
    def replace_current(self):
        editor=self.window.editor()
        if not editor or editor.isReadOnly():return
        if self.revision!=editor.revision or self.editor_identity!=editor.model.identity or self.search_signature!=self.signature():self.refresh()
        if self.pending or not self.matches:return
        self.update_count()
        if self.current<0:self.navigate();return
        self._replace(self.current)
    def replace_all(self):self._replace(None)
    def _replace(self,only_index):
        self.timer.stop()
        editor=self.window.editor()
        if not editor or editor.isReadOnly():
            self.show_error('Редактор доступен только для чтения.');return
        options=dict(self.options(),replacement=self.replacement.text(),only_index=only_index)
        data={'source':editor.toPlainText(),'needle':self.query.text(),'options':options,'editor':editor.model.identity,'revision':editor.revision}
        if not data['needle']:return
        if self.regex.isChecked():
            try:self.pending=self.window.workbench.submit('replace',**data);self.count.setText('Замена…')
            except RuntimeError as exc:self.show_error(str(exc))
        else:
            try:self.receive(dict(search_text(data['source'],data['needle'],**options),**data,action='replace'))
            except Exception as exc:self.show_error(str(exc))
    def apply(self,text):
        editor=self.window.editor()
        if not editor or editor.isReadOnly():return
        if text==editor.toPlainText():return
        position=editor.textCursor().position();scroll=editor.verticalScrollBar().value()
        cursor=QTextCursor(editor.document());cursor.beginEditBlock();cursor.select(QTextCursor.SelectionType.Document);cursor.insertText(text);cursor.endEditBlock()
        cursor.setPosition(min(position,editor.document().characterCount()-1));editor.setTextCursor(cursor);editor.verticalScrollBar().setValue(scroll)
        self.queue_refresh()
