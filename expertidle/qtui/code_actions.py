"""Opt-in static actions, explicit diff approval and the editor context menu."""
from __future__ import annotations

import weakref
from PySide6.QtCore import QObject,Signal,Qt,QTimer,QEvent,QPoint,QRect
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QApplication,QHBoxLayout,QLabel,QListWidget,QListWidgetItem,
    QSplitter,QInputDialog,QFrame,QToolTip,QWidget)
from shiboken6 import isValid
from .review import ReviewDialog
from .design import Button
from .feedback import MotionMenu
from .theme_runtime import theme_styles,T
from ..code_edits import source_hash,checked_edits,MAX_STATIC_SOURCE
from ..syntax import qt_offsets
from ..runtime import console_python
from ..worker_manager import WorkerManager,WorkerLimits,WorkerBusy
from ..worker_protocol import ProtocolError


class ActionReview(ReviewDialog):
    def __init__(self,controller,editor,*,usages=False):
        super().__init__(controller.window,'Вхождения в текущем файле' if usages else 'Действия с кодом',editor.model.title+(' · статический поиск по областям видимости' if usages else ' · правка только в текущем буфере, с обычным Undo'))
        self.usages=usages
        self.controller=controller;self.identity=editor.model.identity;self.revision=editor.revision
        self.before=editor.toPlainText();self.hash=source_hash(self.before);self.line,self.column=editor.line_column()
        self.active=True;self.invalidated=False;self.applied=False;self.pending=False;self.actions=[];self.rename_available=False;self.symbol='';self.request_id=None;self.approved_id=None
        self.setWindowModality(Qt.WindowModality.WindowModal);self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.items=QListWidget();self.items.setAccessibleName('Доступные исправления');self.items.currentRowChanged.connect(self.preview)
        self.items.setTextElideMode(Qt.TextElideMode.ElideRight);self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.diff=self.viewer();self.diff.setAccessibleName('Предпросмотр изменения исходника')
        split=QSplitter(Qt.Orientation.Horizontal);split.addWidget(self.items);split.addWidget(self.diff);split.setSizes([320,650]);self.box.addWidget(split,1)
        self.explanation=QLabel('');self.explanation.setWordWrap(True);self.explanation.setTextFormat(Qt.TextFormat.PlainText);self.box.addWidget(self.explanation)
        self.notice=QLabel('Статический анализ в отдельном процессе…');self.notice.setWordWrap(True);self.notice.setTextFormat(Qt.TextFormat.PlainText);self.box.addWidget(self.notice)
        row=QHBoxLayout();self.rename_button=Button('Переименовать локальное имя…',glyph='code',small=True,motion=self.motion)
        self.rename_button.setEnabled(False);self.rename_button.clicked.connect(self.rename);row.addWidget(self.rename_button);row.addStretch()
        self.rename_button.setVisible(not usages)
        cancel=Button('Отмена',motion=self.motion);cancel.clicked.connect(self.reject);row.addWidget(cancel)
        self.apply_button=Button('Применить',glyph='check',tone='cyan',motion=self.motion);self.apply_button.primary=True
        self.apply_button.setEnabled(False);self.apply_button.clicked.connect(self.apply);row.addWidget(self.apply_button);self.box.addLayout(row)
        if usages:self.apply_button.setText('Перейти');self.items.itemActivated.connect(lambda *_:self.apply())
        self.finished.connect(self.finish)

    def editor(self):return self.controller.editor(self.identity)
    def current(self):
        row=self.items.currentRow();return self.actions[row] if 0<=row<len(self.actions) else None
    def valid(self):
        editor=self.editor()
        return self.active and not self.invalidated and editor is not None and self.controller.window.editor() is editor and (self.usages or not editor.isReadOnly()) and editor.revision==self.revision and editor.toPlainText()==self.before
    def populate(self,result,*,rename=False):
        self.pending=False
        if rename and not result.get('actions'):
            self.notice.setText(result.get('message') or 'Не удалось безопасно переименовать имя.');self.rename_button.setEnabled(self.rename_available and self.valid());self.preview();return
        self.actions=result.get('actions',[])[:16]
        if not rename:
            self.rename_available=result.get('rename_available',False);self.symbol=result.get('symbol') or ''
        self.items.clear()
        for value in self.actions:
            item=QListWidgetItem(value['title']);item.setToolTip(value['title']);self.items.addItem(item)
        self.explanation.setText('\n'.join(e['code']+': '+e['message'] for e in result.get('explanations',[])[:3]))
        self.notice.setText(result.get('message') or 'Проверь diff. Применение не сохраняет исходный файл на диске.')
        self.rename_button.setEnabled(self.rename_available and self.valid())
        self.rename_button.setToolTip('Локальная переменная функции/генератора; проверка затенения имён.')
        if self.actions:self.items.setCurrentRow(0)
        else:self.diff.setPlainText('Для этой позиции безопасных правок нет.')
        self.preview()
    def preview(self,*_):
        value=self.current()
        if value:
            if self.usages:
                lines=self.before.split('\n');line=value['line'];a=max(0,line-3);b=min(len(lines),line+2)
                self.diff.setPlainText('\n'.join(f'{i+1:>5}  {lines[i]}' for i in range(a,b)))
            else:self.diff.setPlainText(value.get('diff','')+('\n… Показана только часть diff.' if value.get('diff_limited') else ''))
        self.apply_button.setEnabled(bool(value) and self.valid() and not self.pending and not self.applied)
    def populate_usages(self,result):
        self.pending=False;self.actions=result.get('items',[])[:2000];self.items.clear()
        for value in self.actions:self.items.addItem(f"Строка {value['line']}, столбец {value['column']+1}")
        self.notice.setText(result.get('message','')+(' Показаны первые 2000 вхождений.' if result.get('limited') else ''))
        if self.actions:self.items.setCurrentRow(0)
        else:self.diff.setPlainText('Совпадения не найдены.');self.preview()
    def invalidate(self):
        self.invalidated=True
        self.apply_button.setEnabled(False);self.rename_button.setEnabled(False)
        self.notice.setText('Документ изменился или закрыт. Открой действия заново для текущего текста.')
    def rename(self):
        if self.pending:return
        if not self.valid():self.invalidate();return
        name,ok=QInputDialog.getText(self,'Локальное переименование','Новое имя переменной:',text=self.symbol)
        if ok:self.controller.request(self,'code.rename',new_name=name)
    def apply(self):
        if self.pending or self.applied:return
        if not self.valid():self.invalidate();return
        value=self.current()
        if value is None:return
        if self.usages:
            editor=self.editor();self.accept();self.controller.window.show_editor();editor.go_to(value['line'],value['column']);return
        if value.get('document_id')!=self.identity or value.get('revision')!=self.revision or value.get('source_hash')!=self.hash:
            self.invalidate();return
        self.approved_id=value.get('id')
        editor=self.editor()
        if editor.snippet_session is not None:editor.snippet_session.flush()
        if not self.valid():self.invalidate();return
        path=editor.model.file.path
        if path is None:self.apply_verified();return
        self.controller.request(self,'code.verify_file',path=str(path),fingerprint=editor.model.file.fingerprint)
    def apply_verified(self):
        if not self.valid():self.invalidate();return
        value=self.current()
        if value is None or self.applied:return
        if value.get('id')!=self.approved_id:
            self.notice.setText('Выбрана другая правка. Проверь её diff и нажми «Применить» ещё раз.');self.preview();return
        try:edits=checked_edits(self.before,value['edits'])
        except ValueError as exc:self.notice.setText(str(exc));self.apply_button.setEnabled(False);return
        editor=self.editor();editor.end_snippet();position=editor.textCursor();scroll=editor.verticalScrollBar().value()
        offsets=qt_offsets(self.before,[p for edit in edits for p in (edit['start'],edit['end'])])
        cursor=QTextCursor(editor.document());cursor.beginEditBlock()
        try:
            for edit in reversed(edits):
                cursor.setPosition(offsets[edit['start']]);cursor.setPosition(offsets[edit['end']],QTextCursor.MoveMode.KeepAnchor);cursor.insertText(edit['text'])
        finally:cursor.endEditBlock()
        editor.setTextCursor(position);editor.verticalScrollBar().setValue(scroll)
        self.applied=True;self.controller.window.message('Правка применена. Ctrl+Z отменяет её; файл сохраняется отдельно.');self.accept()
    def finish(self,*_):
        if not self.active:return
        self.active=False;self.controller.cancel_dialog(self)


class CodeActions(QObject):
    ready=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.closed=False;self.jobs={};self.dialogs=set()
        self.bar=None;self.origin=None;self.selection_editor=None;self.filter_active=False
        self.selection_timer=QTimer(self);self.selection_timer.setSingleShot(True);self.selection_timer.setInterval(180);self.selection_timer.timeout.connect(self.show_selection)
        self.manager=WorkerManager(limits=WorkerLimits(max_workers=1,timeout_seconds=8),notify=self.ready.emit)
        self.ready.connect(self.poll,Qt.ConnectionType.QueuedConnection)
    def editor(self,identity):
        if self.closed:return None
        return next((editor for editor in self.window.editors() if isValid(editor) and editor.model.identity==identity),None)
    def show(self,*,usages=False):
        self.hide_bar();self.selection_timer.stop()
        editor=self.window.editor()
        if editor is None or (editor.isReadOnly() and not usages):return
        editor.end_snippet();editor.completion.hide()
        for dialog in list(self.dialogs):
            if isValid(dialog) and dialog.active and dialog.identity==editor.model.identity:
                if dialog.usages==usages:dialog.raise_();dialog.activateWindow();return
                dialog.reject()
        dialog=ActionReview(self,editor,usages=usages);self.dialogs.add(dialog);dialog.show();self.request(dialog,'code.usages' if usages else 'code.actions')
    def request(self,dialog,kind,**extra):
        if self.closed or not dialog.active or not dialog.valid():dialog.invalidate();return
        if kind!='code.verify_file' and len(dialog.before)>MAX_STATIC_SOURCE:
            dialog.populate({'actions':[],'message':'Статические действия ограничены 400000 символами. Исходник не изменён.','rename_available':False});return
        payload=extra if kind=='code.verify_file' else {'source':dialog.before,'line':dialog.line,'column':dialog.column,
                    'indent_width':self.window.data.get('indent_width',4),**extra}
        try:
            identity=self.manager.submit(kind,payload,project_id=str(self.window.project),document_id=dialog.identity,
                revision=dialog.revision,interpreter=console_python(),latest_key='code:'+dialog.identity)
        except ProtocolError:
            dialog.notice.setText('Данные превышают лимит безопасной передачи: до 1 МиБ JSON. Действие не запущено.');return
        except (WorkerBusy,ValueError,RuntimeError) as exc:
            dialog.notice.setText('Не удалось подготовить действие: '+str(exc));return
        self.jobs[identity]=(weakref.ref(dialog),kind,str(self.window.project));dialog.request_id=identity
        dialog.pending=True;dialog.apply_button.setEnabled(False);dialog.rename_button.setEnabled(False);dialog.items.setEnabled(False)
        dialog.notice.setText('Проверяем состояние файла…' if kind=='code.verify_file' else 'Статический анализ в отдельном процессе…')
    def poll(self):
        if self.closed:return
        for event in self.manager.drain():
            message=event.message;status=message.get('status')
            if status not in ('completed','failed','cancelled'):continue
            route=self.jobs.pop(message['request_id'],None)
            if route is None:continue
            target,kind,project=route;dialog=target()
            if dialog is None or not isValid(dialog) or not dialog.active:continue
            if dialog.request_id!=message['request_id']:continue
            dialog.pending=False;dialog.items.setEnabled(True)
            if event.stale or project!=str(self.window.project) or not dialog.valid():dialog.invalidate();continue
            if status!='completed':
                dialog.notice.setText(message.get('error',{}).get('message') or 'Действие отменено.');dialog.rename_button.setEnabled(dialog.rename_available and dialog.valid());dialog.preview();continue
            result=message['payload']
            if kind=='code.verify_file':
                if result.get('valid'):dialog.apply_verified()
                else:dialog.notice.setText(result.get('message') or 'Файл изменился.');dialog.apply_button.setEnabled(False)
            elif kind=='code.usages':dialog.populate_usages(result)
            else:dialog.populate(result,rename=kind=='code.rename')
    def cancel_dialog(self,dialog):
        self.dialogs.discard(dialog)
        for identity,(target,_,__) in list(self.jobs.items()):
            if target() is dialog:self.manager.cancel(identity)
    def document_changed(self,editor):
        self.hide_bar();self.selection_timer.stop()
        self.manager.invalidate(document_id=editor.model.identity)
        for dialog in list(self.dialogs):
            if isValid(dialog) and dialog.identity==editor.model.identity and not dialog.applied:dialog.invalidate()
    def context_changed(self):
        self.hide_bar();self.selection_timer.stop()
        current=self.window.editor()
        for dialog in list(self.dialogs):
            if isValid(dialog) and dialog.active and (current is None or current.model.identity!=dialog.identity):
                self.manager.invalidate(document_id=dialog.identity);dialog.invalidate()
    def selection_changed(self,editor):
        self.hide_bar();self.selection_timer.stop();self.selection_editor=weakref.ref(editor)
        if self.closed or self.window.editor() is not editor or not editor.textCursor().hasSelection() or editor.snippet_session is not None:return
        if editor.completion.isVisible() or QApplication.activeModalWidget() is not None:return
        self.selection_timer.start()
    def show_selection(self):
        editor=self.selection_editor() if self.selection_editor else None
        if self.closed or editor is None or not isValid(editor) or self.window.editor() is not editor:return
        if not editor.textCursor().hasSelection() or editor.snippet_session is not None or editor.completion.isVisible():return
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None or QApplication.mouseButtons()!=Qt.MouseButton.NoButton:return
        if self.bar is None:
            # A child overlay has no native activation/taskbar window and
            # cannot steal the editor's focus when it becomes visible.
            self.bar=QFrame(self.window)
            self.bar.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating);self.bar.setObjectName('selection_actions')
            self.bar.setAccessibleName('Действия с выделением');self.bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            theme_styles(self.bar,lambda:f'QFrame#selection_actions{{background:{T("popup.background")};border:1px solid {T("base.line")};border-radius:8px;}}')
            row=QHBoxLayout(self.bar);row.setContentsMargins(6,5,6,5);row.setSpacing(3);self.bar_buttons={}
            for key,glyph,title in [('run','play','Выполнить выделение Python'),('comment','code','Комментировать / раскомментировать'),
                ('indent','into','Увеличить отступ'),('outdent','out','Уменьшить отступ'),('fix','warning','Быстрое исправление…'),('more','down','Все контекстные действия · Ctrl+.')]:
                button=Button('',glyph=glyph,small=True,motion=self.window.motion);button.flat=True;button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setToolTip(title);button.setAccessibleName(title);button.clicked.connect(lambda checked=False,k=key:self.bar_action(k));row.addWidget(button);self.bar_buttons[key]=button
        cursor=editor.textCursor();self.origin=(weakref.ref(editor),editor.revision,cursor.selectionStart(),cursor.selectionEnd())
        writable=not editor.isReadOnly()
        for key in ('comment','indent','outdent','fix'):self.bar_buttons[key].setEnabled(writable)
        self.bar_buttons['run'].setEnabled(not self.window.debug and self.window.kernel.state in ('offline','ready'))
        self.bar.adjustSize();rect=editor.cursorRect();point=editor.viewport().mapToGlobal(rect.bottomLeft())
        screen=editor.screen().availableGeometry().intersected(QRect(self.window.mapToGlobal(QPoint(0,0)),self.window.size()))
        x=max(screen.left()+6,min(point.x(),screen.right()-self.bar.width()-6));y=point.y()+6
        if y+self.bar.height()>screen.bottom()-6:y=editor.viewport().mapToGlobal(rect.topLeft()).y()-self.bar.height()-6
        y=max(screen.top()+6,min(y,screen.bottom()-self.bar.height()-6));self.bar.move(self.window.mapFromGlobal(QPoint(x,y)))
        QToolTip.hideText();self.bar.show();self.bar.raise_()
        if not self.filter_active:QApplication.instance().installEventFilter(self);self.filter_active=True
    def hide_bar(self):
        self.origin=None
        if self.filter_active:QApplication.instance().removeEventFilter(self);self.filter_active=False
        if self.bar is not None and isValid(self.bar):self.bar.hide()
    def bar_action(self,key):
        snapshot=self.origin
        if snapshot is None:return
        target,revision,start,end=snapshot;editor=target()
        if editor is None or not isValid(editor) or self.window.editor() is not editor or editor.revision!=revision:return
        cursor=editor.textCursor()
        if (cursor.selectionStart(),cursor.selectionEnd())!=(start,end):self.hide_bar();return
        self.hide_bar();self.selection_timer.stop()
        if key=='more':self.show_menu();return
        if key=='run':
            if not self.window.debug and self.window.kernel.state in ('offline','ready'):self.window.run_selection()
            return
        if editor.isReadOnly():return
        from ..documents import comment_text,indent_text
        if key=='comment':editor.transform_lines(comment_text)
        elif key in ('indent','outdent'):editor.transform_lines(lambda text:indent_text(text,key=='outdent',self.window.data.get('indent_width',4)))
        elif key=='fix':self.show()
    def eventFilter(self,obj,event):
        if self.closed or not self.filter_active:return False
        if self.bar is None or not isValid(self.bar):self.hide_bar();return False
        kind=event.type()
        if kind==QEvent.Type.MouseButtonPress:
            inside=isinstance(obj,QWidget) and (obj is self.bar or self.bar.isAncestorOf(obj))
            if not inside:self.hide_bar()
        elif kind==QEvent.Type.KeyPress:
            if event.key()==Qt.Key.Key_Escape:self.hide_bar();self.selection_timer.stop();return True
            if event.key() not in (Qt.Key.Key_Shift,Qt.Key.Key_Control,Qt.Key.Key_Alt,Qt.Key.Key_Meta):self.hide_bar()
        elif kind in (QEvent.Type.Wheel,QEvent.Type.WindowDeactivate):self.hide_bar()
        elif kind in (QEvent.Type.Move,QEvent.Type.Resize) and obj is self.window:self.hide_bar()
        return False
    def show_menu(self,*,standard=False,point=None):
        self.hide_bar();self.selection_timer.stop()
        editor=self.window.editor()
        if editor is None:return
        identity=editor.model.identity;revision=editor.revision;selection=(editor.textCursor().selectionStart(),editor.textCursor().selectionEnd());used=[False]
        menu=editor.createStandardContextMenu() if standard else MotionMenu('Действия с кодом',self.window,motion=self.window.motion)
        menu.setToolTipsVisible(True)
        if standard:menu.addSeparator()
        def invoke(callback,*,write=False,selected=False):
            current=self.editor(identity)
            if used[0] or current is not editor or self.window.editor() is not editor or editor.revision!=revision:return
            if write and editor.isReadOnly():return
            if selected and (not editor.textCursor().hasSelection() or (editor.textCursor().selectionStart(),editor.textCursor().selectionEnd())!=selection):return
            used[0]=True;callback()
        selected=editor.textCursor().hasSelection();writable=not editor.isReadOnly()
        def item(title,callback,enabled=True,*,write=False,selection=False):
            action=menu.addAction(title);action.setEnabled(enabled)
            if not enabled:action.setToolTip('Недоступно для текущего выделения или состояния редактора.')
            action.triggered.connect(lambda checked=False:invoke(callback,write=write,selected=selection));return action
        item('Выполнить выделение',self.window.run_selection,selected and not self.window.debug,selection=True)
        from ..documents import comment_text,indent_text
        item('Комментировать / раскомментировать',lambda:editor.transform_lines(comment_text),selected and writable,write=True,selection=True)
        item('Увеличить отступ',lambda:editor.transform_lines(lambda text:indent_text(text,False,self.window.data.get('indent_width',4))),selected and writable,write=True,selection=True)
        item('Уменьшить отступ',lambda:editor.transform_lines(lambda text:indent_text(text,True,self.window.data.get('indent_width',4))),selected and writable,write=True,selection=True)
        item('Форматировать документ с предпросмотром…',self.window.format_document,writable,write=True)
        item('Копировать фрагмент',editor.copy,selected,selection=True)
        item('Копировать путь',lambda:QApplication.clipboard().setText(str(editor.model.file.path)),editor.model.file.path is not None)
        import keyword
        word=editor.textCursor();word.select(QTextCursor.SelectionType.WordUnderCursor);name=word.selectedText()
        identifier=name.isidentifier() and not keyword.iskeyword(name)
        menu.addSeparator();item('Перейти к определению',lambda:self.window.request_analysis(editor,'goto'),identifier)
        item('Вхождения в текущем файле…',lambda:self.show(usages=True),identifier)
        item('Быстрое исправление…',self.show,writable,write=True)
        item('Вставить шаблон…',self.window.show_snippets,writable and not selected,write=True)
        item('Обернуть выделение в…',self.window.wrap_selection,writable and selected,write=True,selection=True)
        explanations=[d['message'] for d in editor.diagnostics if d['line']==editor.line_column()[0]]
        if explanations:
            def explain():
                from PySide6.QtWidgets import QMessageBox
                from ..code_edits import EXPLANATIONS
                rows=[d.get('code','')+': '+d['message']+'\n'+EXPLANATIONS.get(d.get('code'),'Нет локального описания.') for d in editor.diagnostics if d['line']==editor.line_column()[0]]
                box=QMessageBox(self.window);box.setWindowTitle('Локальное объяснение диагностики');box.setTextFormat(Qt.TextFormat.PlainText);box.setText('\n\n'.join(rows[:3]));box.exec()
            item('Объяснение ошибки…',explain)
        try:menu.exec(point or editor.viewport().mapToGlobal(editor.cursorRect().bottomLeft()))
        finally:menu.deleteLater()
    def dispose(self):
        if self.closed:return
        self.closed=True;self.hide_bar();self.selection_timer.stop()
        for dialog in list(self.dialogs):
            if isValid(dialog):dialog.reject()
        self.manager.close();self.manager.drain();self.jobs.clear();self.dialogs.clear()
        if self.bar is not None and isValid(self.bar):self.bar.deleteLater()
