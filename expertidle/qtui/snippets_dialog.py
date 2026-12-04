"""Lazy local snippet library. Preview and management never execute a template."""
from __future__ import annotations

import copy
import uuid

from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QLabel,
    QPlainTextEdit,QSplitter,QListWidget,QListWidgetItem,QFileDialog,QMessageBox,QSpinBox,QScrollArea,QFrame,
    QTableWidget,QTableWidgetItem,QAbstractItemView)
from .review import ReviewDialog
from .design import Button,code_font,ElidedLabel
from .theme_runtime import T,theme_styles,theme_rgba
from ..snippets import render,validate_snippet


def code_box(edit,window,size=11):
    edit.setFont(code_font(size=size));edit.setTabStopDistance(edit.fontMetrics().horizontalAdvance(' ')*window.data.get('indent_width',4))
    edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    theme_styles(edit,lambda:f'QPlainTextEdit{{background:{T("editor.background")};color:{T("editor.text")};border:1px solid {T("base.line")};border-radius:8px;padding:8px;}}')


class EditSnippet(ReviewDialog):
    def __init__(self,window,store,value,*,original_id=None):
        super().__init__(window,'Пользовательский шаблон','Статический текст. Маркеры ${1}, ${2}… связаны с явно заданными полями; ${0} — финальная позиция.')
        self.store=store;self.original_id=original_id;self.result_id=None
        self.setWindowModality(Qt.WindowModality.WindowModal)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
        content=QWidget();scroll.setWidget(content);content_box=QVBoxLayout(content);content_box.setContentsMargins(0,0,0,0);content_box.setSpacing(12);self.box.addWidget(scroll,1)
        form=QFormLayout();self.identifier=QLineEdit(value['id']);self.title=QLineEdit(value['title'])
        self.description=QPlainTextEdit(value['description']);self.description.setMaximumHeight(64);self.description.setMinimumHeight(48)
        theme_styles(self.description,lambda:f'QPlainTextEdit{{background:{T("editor.background")};color:{T("editor.text")};border:1px solid {T("base.line")};border-radius:6px;padding:6px;}}')
        self.minor=QSpinBox();self.minor.setRange(0,15);self.minor.setValue(value['min_python'][1])
        form.addRow('ID',self.identifier);form.addRow('Название',self.title);form.addRow('Описание',self.description);form.addRow('Минимальная версия Python 3.',self.minor);content_box.addLayout(form)
        self.body=QPlainTextEdit(value['body']);code_box(self.body,window);self.body.setAccessibleName('Текст шаблона');self.body.setMinimumHeight(160)
        self.body.setPlaceholderText('def ${1}():\n\t${2}');content_box.addWidget(self.body,2)
        note=QLabel('Добавь строку для каждого ${номер} из текста. Повтор одного номера связывает значения; 0 задаёт финальную позицию курсора. Отступ уровня — Tab или 4 пробела.');note.setWordWrap(True);note.setTextFormat(Qt.TextFormat.PlainText);content_box.addWidget(note)
        self.fields=QTableWidget(0,2);self.fields.setHorizontalHeaderLabels(['Номер','Значение по умолчанию'])
        self.fields.verticalHeader().hide();self.fields.horizontalHeader().setStretchLastSection(True);self.fields.setColumnWidth(0,80)
        self.fields.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.fields.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.fields.setAccessibleName('Поля шаблона');self.fields.setMinimumHeight(100);self.fields.setMaximumHeight(180);content_box.addWidget(self.fields)
        self.fields.setFont(code_font(size=10))
        theme_styles(self.fields,lambda:f'QTableWidget{{background:{T("editor.background")};color:{T("editor.text")};border:1px solid {T("base.line")};border-radius:6px;selection-background-color:{T("editor.selection")};selection-color:{T("editor.selection_text")};}}'
            f'QHeaderView::section{{background:{T("base.raised")};color:{T("editor.text")};border:0;padding:6px;}}')
        field_actions=QHBoxLayout()
        add=Button('Добавить поле',glyph='plus',small=True,motion=window.motion);add.clicked.connect(self.add_field);field_actions.addWidget(add)
        remove=Button('Убрать поле',glyph='close',small=True,motion=window.motion);remove.clicked.connect(self.remove_field);field_actions.addWidget(remove);field_actions.addStretch();content_box.addLayout(field_actions)
        label=QLabel('Значение выбранного поля (можно несколько строк)');content_box.addWidget(label)
        self.default_editor=QPlainTextEdit();code_box(self.default_editor,window,10);self.default_editor.setMinimumHeight(90);self.default_editor.setAccessibleName('Значение выбранного поля')
        content_box.addWidget(self.default_editor,1);self.loading_field=False
        self.fields.currentCellChanged.connect(self.select_field);self.default_editor.textChanged.connect(self.update_field)
        for field in value['placeholders']:self.append_field(field['id'],field['default'])
        if self.fields.rowCount():self.fields.setCurrentCell(0,0)
        else:self.select_field()
        self.notice=QLabel('');self.notice.setWordWrap(True);self.notice.setTextFormat(Qt.TextFormat.PlainText);self.box.addWidget(self.notice)
        row=QHBoxLayout();row.addStretch();cancel=Button('Отмена',motion=window.motion);cancel.clicked.connect(self.reject);row.addWidget(cancel)
        self.save_button=Button('Сохранить шаблон',glyph='save',tone='cyan',motion=window.motion);self.save_button.clicked.connect(self.save);row.addWidget(self.save_button);self.box.addLayout(row)

    def append_field(self,identity,default):
        row=self.fields.rowCount();self.fields.insertRow(row)
        self.fields.setItem(row,0,QTableWidgetItem(str(identity)))
        item=QTableWidgetItem(default.replace('\n',' ↵ '));item.setData(Qt.ItemDataRole.UserRole,default)
        item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEditable);self.fields.setItem(row,1,item)

    def select_field(self,*_):
        row=self.fields.currentRow();item=self.fields.item(row,1)
        self.loading_field=True
        try:self.default_editor.setPlainText(item.data(Qt.ItemDataRole.UserRole) if item else '')
        finally:self.loading_field=False
        self.default_editor.setEnabled(item is not None)

    def update_field(self):
        if self.loading_field:return
        row=self.fields.currentRow();item=self.fields.item(row,1)
        if item:
            value=self.default_editor.toPlainText();item.setData(Qt.ItemDataRole.UserRole,value);item.setText(value.replace('\n',' ↵ '))

    def add_field(self):
        if self.fields.rowCount()>=64:self.notice.setText('В одном шаблоне не более 64 полей.');return
        used={self.fields.item(row,0).text().strip() for row in range(self.fields.rowCount())}
        identity=next(n for n in range(1,65) if str(n) not in used)
        self.append_field(identity,'');self.fields.setCurrentCell(self.fields.rowCount()-1,0);self.default_editor.setFocus()

    def remove_field(self):
        row=self.fields.currentRow()
        if row<0:return
        self.fields.removeRow(row);self.select_field()

    def save(self):
        try:
            fields=[]
            for row in range(self.fields.rowCount()):
                try:identity=int(self.fields.item(row,0).text().strip())
                except ValueError:raise ValueError('Номер поля — целое число от 0 до 64.') from None
                fields.append({'id':identity,'default':self.fields.item(row,1).data(Qt.ItemDataRole.UserRole)})
            value=validate_snippet({'id':self.identifier.text().strip(),'title':self.title.text().strip(),
                'description':self.description.toPlainText(),'scope':'python','body':self.body.toPlainText(),
                'placeholders':fields,
                'min_python':[3,self.minor.value()],'source':'user'},user_only=True)
            if any(item['id']==value['id'] and item['id']!=self.original_id for item in self.store.all()):
                raise ValueError('Этот ID уже существует. Выбери другой ID.')
            items=[item for item in self.store.users if item['id']!=self.original_id]+[value]
            self.store.replace(items)
        except (OSError,ValueError) as exc:self.notice.setText(str(exc));return
        self.result_id=value['id'];self.accept()


class SnippetLibrary(ReviewDialog):
    def __init__(self,window):
        super().__init__(window,'Шаблоны Python','Вставка одним Undo · Tab / Shift+Tab — поля · Esc — закончить. Предпросмотр ничего не запускает.')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.store=window.snippet_store();self.origin=window.editor()
        self.revision=self.origin.revision if self.origin else None
        self.cursor=self.origin.textCursor() if self.origin else None
        self.active=True;self.manager=None;self.probe_id=None;self.probe_key=None;self.child=None;self.preview_error=''
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.poll_version)
        self.finished.connect(self.finish)
        searchrow=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Поиск по имени, ID или описанию…');self.search.setAccessibleName('Поиск шаблонов');self.search.textChanged.connect(self.refresh)
        searchrow.addWidget(self.search,1);self.check=Button('Проверить Python',glyph='refresh',small=True,motion=window.motion);self.check.clicked.connect(self.probe_version);searchrow.addWidget(self.check);self.box.addLayout(searchrow)
        split=QSplitter(Qt.Orientation.Horizontal);self.items=QListWidget();self.items.setAccessibleName('Шаблоны Python');self.items.currentItemChanged.connect(self.preview)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.items.setTextElideMode(Qt.TextElideMode.ElideRight)
        theme_styles(self.items,lambda:f'QListWidget{{background:{T("editor.background")};color:{T("editor.text")};border:1px solid {T("base.line")};border-radius:8px;padding:4px;}}'
            f'QListWidget::item{{padding:9px 6px;margin:2px;border-left:2px solid transparent;border-radius:5px;}}'
            f'QListWidget::item:selected{{background:{T("base.hover")};border-left:2px solid {T("focus")};}}'
            f'QListWidget::item:hover{{background:{T("base.raised")};}}')
        split.addWidget(self.items);self.preview_text=QPlainTextEdit();self.preview_text.setReadOnly(True);self.preview_text.setFont(code_font(size=12));self.preview_text.setAccessibleName('Предпросмотр шаблона')
        theme_styles(self.preview_text,lambda:f'QPlainTextEdit{{background:{T("editor.background")};color:{T("editor.text")};border:1px solid {T("base.line")};border-radius:8px;padding:10px;}}')
        split.addWidget(self.preview_text);split.setSizes([300,650]);self.box.addWidget(split,1)
        self.metadata=ElidedLabel('');self.metadata.setFixedHeight(24);self.metadata.setTextFormat(Qt.TextFormat.PlainText);self.box.addWidget(self.metadata)
        self.notice=QLabel(self.store.error);self.notice.setWordWrap(True);self.notice.setTextFormat(Qt.TextFormat.PlainText);self.box.addWidget(self.notice)
        recovery=QHBoxLayout();self.recover_button=Button('Восстановить файл шаблонов…',small=True,motion=window.motion)
        self.recover_button.clicked.connect(self.recover);recovery.addWidget(self.recover_button)
        reload_button=Button('Перечитать файл',glyph='refresh',small=True,motion=window.motion)
        reload_button.clicked.connect(self.reload);recovery.addWidget(reload_button);recovery.addStretch();self.box.addLayout(recovery)
        management=QHBoxLayout();management.setSpacing(6);self.controls={}
        for key,title,callback in [('new','Новый',lambda:self.edit()),('copy','Копировать',lambda:self.edit(copy_item=True)),
            ('edit','Изменить',lambda:self.edit(existing=True)),('delete','Удалить',self.delete),('import','Импорт JSON',self.import_file),('export','Экспорт JSON',self.export_file)]:
            button=Button(title,small=True,motion=window.motion);button.clicked.connect(callback);management.addWidget(button);self.controls[key]=button
        self.box.addLayout(management)
        footer=QHBoxLayout();self.state=QLabel('');self.state.setWordWrap(True);self.state.setTextFormat(Qt.TextFormat.PlainText);footer.addWidget(self.state,1)
        close=Button('Закрыть',motion=window.motion);close.clicked.connect(self.reject);footer.addWidget(close)
        self.insert_button=Button('Вставить',glyph='code',tone='cyan',motion=window.motion);self.insert_button.clicked.connect(self.insert);footer.addWidget(self.insert_button);self.box.addLayout(footer)
        self.refresh()
        if window.snippet_python_version() is None:QTimer.singleShot(0,self.probe_version)

    def selected(self):
        item=self.items.currentItem();return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self):
        self.recover_button.setVisible(bool(self.store.error))
        previous=self.selected();identity=previous['id'] if previous else None
        query=self.search.text().casefold();self.items.blockSignals(True);self.items.clear();selected=0
        for value in self.store.all():
            if query and query not in ' '.join((value['id'],value['title'],value['description'])).casefold():continue
            item=QListWidgetItem(value['title']+'  ·  '+('встроенный' if value['source']=='built-in' else 'мой'))
            item.setData(Qt.ItemDataRole.UserRole,value);item.setToolTip(value['description'] or value['id']);self.items.addItem(item)
            if value['id']==identity:selected=self.items.count()-1
        self.items.blockSignals(False)
        if self.items.count():self.items.setCurrentRow(selected)
        self.preview()

    def preview(self,*_):
        value=self.selected();self.preview_text.clear();self.preview_error=''
        for key in ('copy','edit','delete'):self.controls[key].setEnabled(bool(value) and (key=='copy' or value['source']=='user'))
        if value:
            try:result=render(value,indent_width=self.window.data.get('indent_width',4))
            except ValueError as exc:
                self.preview_error=str(exc);self.sync_insert();return
            self.preview_text.setPlainText(result.text)
            from PySide6.QtGui import QTextCursor
            from PySide6.QtWidgets import QTextEdit
            from ..syntax import qt_offsets
            offsets=qt_offsets(result.text,[p for _,a,b in result.fields for p in (a,b)])
            fields=[]
            for _,a,b in result.fields:
                selection=QTextEdit.ExtraSelection();selection.cursor=QTextCursor(self.preview_text.document())
                selection.cursor.setPosition(offsets[a]);selection.cursor.setPosition(offsets[b],QTextCursor.MoveMode.KeepAnchor)
                selection.format.setBackground(theme_rgba('base.violet',45));fields.append(selection)
            self.preview_text.setExtraSelections(fields)
            description=value['description'] or 'Статический шаблон'
            self.metadata.setText(f"{value['id']} · Python {'.'.join(map(str,value['min_python']))}+ · {description.replace(chr(10),' · ')}")
            from html import escape
            self.metadata.setToolTip('<qt>'+escape(description).replace('\n','<br>')+'</qt>')
        else:self.metadata.setText('Нет подходящих шаблонов.')
        self.sync_insert()

    def sync_insert(self):
        value=self.selected();version=self.window.snippet_python_version()
        editor=self.window.editor()
        if self.preview_error:reason=self.preview_error
        elif self.probe_id:reason='Проверяем выбранный Python…'
        elif version is None:reason='Версия выбранного Python не проверена. Нажми «Проверить Python».'
        elif not value:reason='Выбери шаблон.'
        elif tuple(value['min_python'])>version:reason=f"Нужен Python {'.'.join(map(str,value['min_python']))}+, выбран {'.'.join(map(str,version))}."
        elif editor is not self.origin or editor is None or editor.revision!=self.revision:reason='Редактор изменился или закрыт. Открой библиотеку заново.'
        elif editor.isReadOnly():reason='Редактор доступен только для чтения.'
        elif self.cursor.hasSelection():reason='Выделение сохранено. Для обёртки используй явную команду «Обернуть в…».'
        else:reason='Python '+'.'.join(map(str,version))+' · исходный файл изменится только после «Сохранить».'
        allowed=bool(value) and not self.preview_error and not self.probe_id and version is not None and tuple(value['min_python'])<=version and editor is self.origin and editor is not None and editor.revision==self.revision and not editor.isReadOnly() and not self.cursor.hasSelection()
        self.insert_button.setEnabled(allowed);self.state.setText(reason)

    def insert(self):
        self.sync_insert()
        if not self.insert_button.isEnabled():return
        value=copy.deepcopy(self.selected());editor=self.origin;cursor=self.cursor
        self.accept();editor.setTextCursor(cursor)
        try:editor.insert_snippet(value)
        except ValueError as exc:self.window.error(str(exc));return
        editor.setFocus()

    def edit(self,*,existing=False,copy_item=False):
        value=self.selected()
        if existing:
            if not value or value['source']!='user':return
            original=value['id'];value=copy.deepcopy(value)
        else:
            original=None
            if copy_item:
                if not value:return
                value=copy.deepcopy(value);value['id']='user-'+value['id']+'-'+uuid.uuid4().hex[:6];value['id']=value['id'][:64]
                value['title']=value['title'][:90]+' (копия)';value['source']='user'
            else:
                value={'id':'user-'+uuid.uuid4().hex[:8],'title':'Мой шаблон','description':'','scope':'python','source':'user',
                    'body':'def ${1}():\n\t${2}','placeholders':[{'id':1,'default':'function'},{'id':2,'default':'pass'}],'min_python':[3,11]}
        dialog=EditSnippet(self.window,self.store,value,original_id=original);self.child=dialog
        if dialog.exec():self.refresh()
        dialog.deleteLater();self.child=None

    def delete(self):
        value=self.selected()
        if not value or value['source']!='user':return
        if QMessageBox.question(self,'Удалить шаблон',f"Убрать «{value['title']}» из пользовательских шаблонов профиля?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return
        try:self.store.delete(value['id'])
        except (OSError,ValueError) as exc:self.notice.setText(str(exc));return
        self.refresh()

    def reload(self):
        self.store.reload();self.notice.setText(self.store.error or 'Файл шаблонов перечитан.');self.refresh()

    def recover(self):
        if not self.store.error:return
        text='Повреждённый файл будет сохранён рядом под отдельным именем. Создать новый пустой файл пользовательских шаблонов?\n'+str(self.store.path)
        if QMessageBox.question(self,'Восстановление шаблонов',text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return
        try:backup=self.store.recover()
        except (OSError,ValueError) as exc:self.notice.setText(str(exc));return
        self.notice.setText('Исходный файл сохранён: '+str(backup));self.refresh()

    def import_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Импорт шаблонов','','JSON (*.json)')
        if not path:return
        try:self.store.import_file(path)
        except (OSError,ValueError) as exc:self.notice.setText(str(exc));return
        self.notice.setText('Шаблоны импортированы. Код не запускался.');self.refresh()

    def export_file(self):
        path,_=QFileDialog.getSaveFileName(self,'Экспорт пользовательских шаблонов','snippets.json','JSON (*.json)')
        if not path:return
        try:self.store.export_file(path)
        except (OSError,ValueError) as exc:self.notice.setText(str(exc));return
        self.notice.setText('Пользовательские шаблоны экспортированы.')

    def probe_version(self):
        if not self.active or self.probe_id:return
        from ..worker_manager import WorkerManager,WorkerLimits
        from ..runtime import console_python
        if self.manager is None:self.manager=WorkerManager(limits=WorkerLimits(max_workers=1,timeout_seconds=4))
        self.probe_key=self.window.snippet_python_key()
        self.window._snippet_versions.pop(self.probe_key,None)
        try:self.probe_id=self.manager.submit('worker.probe',project_id='snippet-python-version',interpreter=console_python(self.window.interpreter))
        except (OSError,ValueError,RuntimeError) as exc:self.notice.setText(str(exc));return
        self.check.setEnabled(False);self.timer.start();self.sync_insert()

    def poll_version(self):
        for event in self.manager.drain():
            message=event.message
            if message['request_id']!=self.probe_id or message.get('status') not in ('completed','failed','cancelled'):continue
            self.probe_id=None;self.check.setEnabled(True);self.timer.stop()
            if message['status']=='completed':
                try:version=tuple(int(n) for n in message['payload']['python'].split('.')[:2])
                except (KeyError,TypeError,ValueError):self.notice.setText('Python вернул неизвестную версию.');continue
                self.window._snippet_versions[self.probe_key]=version
                if len(self.window._snippet_versions)>16:self.window._snippet_versions.pop(next(iter(self.window._snippet_versions)))
                self.notice.setText('Проверен '+message['payload']['executable'])
            else:self.notice.setText('Не удалось проверить выбранный Python: '+message.get('error',{}).get('message','операция отменена'))
            self.sync_insert()

    def finish(self,*_):
        if not self.active:return
        self.active=False;self.timer.stop()
        if self.manager is not None:self.manager.close()
