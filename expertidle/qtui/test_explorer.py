"""Lazy virtual Test Explorer over structured owned-worker results."""
from __future__ import annotations

from pathlib import Path
import hashlib
import html
import time
from PySide6.QtCore import QObject,Signal,Qt,QAbstractItemModel,QModelIndex
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QTreeView,QPlainTextEdit,QMessageBox,QApplication

from .design import Button,code_font
from ..test_service import TestService,TestBusy


class _Node:
    __slots__=('name','parent','children','record')
    def __init__(self,name,parent=None,record=None):self.name=name;self.parent=parent;self.children=[];self.record=record


class TestTreeModel(QAbstractItemModel):
    def __init__(self,parent=None):super().__init__(parent);self.root=_Node('');self.by_id={}
    def columnCount(self,parent=QModelIndex()):return 3
    def rowCount(self,parent=QModelIndex()):return len((parent.internalPointer() if parent.isValid() else self.root).children)
    def index(self,row,column,parent=QModelIndex()):
        node=parent.internalPointer() if parent.isValid() else self.root
        return self.createIndex(row,column,node.children[row]) if 0<=row<len(node.children) else QModelIndex()
    def parent(self,index):
        if not index.isValid():return QModelIndex()
        parent=index.internalPointer().parent
        if parent is None or parent is self.root:return QModelIndex()
        return self.createIndex(parent.parent.children.index(parent),0,parent)
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole and orientation==Qt.Orientation.Horizontal:return ('Тест','Статус','Время')[section]
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        node=index.internalPointer();record=node.record
        if role==Qt.ItemDataRole.UserRole:return record
        if role==Qt.ItemDataRole.ToolTipRole and record:return '<qt>'+html.escape(record['test_id'])+'</qt>'
        if role!=Qt.ItemDataRole.DisplayRole:return None
        if index.column()==0:return node.name
        if record is None:return ''
        if index.column()==1:return {'not_run':'○ не запускался','running':'◌ выполняется','passed':'✓ пройден','failed':'✕ ошибка проверки','error':'! ошибка','skipped':'↷ пропущен','xfail':'◇ ожидаемая ошибка','xpass':'◆ неожиданный успех','cancelled':'■ отменён','timeout':'⌛ timeout'}.get(record.get('status'),'')
        duration=record.get('duration');return '' if duration is None else f'{duration*1000:.1f} мс'
    def reset_records(self,records):
        self.beginResetModel();self.root=_Node('');self.by_id={};groups={}
        for record in records[:10000]:
            path=record.get('source_path') or 'Ошибки сбора';parts=path.split('/')
            identity_parts=record['test_id'].split('.') if record['framework']=='unittest' else record['test_id'].split('::')
            labels=parts+identity_parts[-2:-1] if record['framework']=='unittest' else parts+identity_parts[1:-1]
            parent=self.root;key=[]
            for label in labels:
                key.append(label);identity=tuple(key)
                node=groups.get(identity)
                if node is None:node=_Node(label,parent);parent.children.append(node);groups[identity]=node
                parent=node
            name=identity_parts[-1];leaf=_Node(name,parent,record);parent.children.append(leaf);self.by_id[record['test_id']]=leaf
        self.endResetModel()
    def update_record(self,record):
        node=self.by_id.get(record['test_id'])
        if node is None:return
        node.record.update(record);row=node.parent.children.index(node)
        left=self.createIndex(row,0,node);right=self.createIndex(row,2,node);self.dataChanged.emit(left,right)
    def record(self,index):return index.internalPointer().record if index.isValid() else None


class TestExplorer(QObject):
    ready=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.closed=False;self.records=[];self.results={};self.failed=[];self.action=None;self.run_id=None;self.source_revisions={}
        self.service=TestService(notify=self.ready.emit);self.ready.connect(self.poll,Qt.ConnectionType.QueuedConnection);self._unknown_results=False
        self.model=TestTreeModel(self);self.panel=QWidget();box=QVBoxLayout(self.panel);box.setContentsMargins(8,8,8,8);box.setSpacing(7)
        row=QHBoxLayout();self.framework=QComboBox();self.framework.addItems(['unittest','pytest']);self.framework.setAccessibleName('Фреймворк тестов');row.addWidget(self.framework)
        for text,callback in [('Обнаружить',self.discover),('Все',self.run_all),('Выбранный',self.run_selected),('★',self.toggle_favorite),('Избранные',self.run_favorites),('Упавшие',self.rerun_failed),('Стоп',self.cancel)]:
            button=Button(text,small=True,motion=window.motion);button.clicked.connect(callback);row.addWidget(button)
        box.addLayout(row);self.history=QComboBox();self.history.setAccessibleName('Последние запуски тестов');box.addWidget(self.history);self.refresh_history()
        self.status=QLabel('Тесты не обнаружены · открытие проекта ничего не запускает.');self.status.setWordWrap(True);box.addWidget(self.status)
        self.tree=QTreeView();self.tree.setModel(self.model);self.tree.setUniformRowHeights(True);self.tree.setAnimated(False);self.tree.setAccessibleName('Дерево тестов');self.tree.setColumnWidth(0,310);self.tree.doubleClicked.connect(self.open_test);box.addWidget(self.tree,2)
        actions=QHBoxLayout()
        for text,callback in [('Открыть тест',self.open_test),('Показать traceback',self.show_traceback),('Копировать вывод',self.copy_output)]:
            button=Button(text,small=True,motion=window.motion);button.clicked.connect(callback);actions.addWidget(button)
        actions.addStretch();box.addLayout(actions)
        self.output=QPlainTextEdit();self.output.setReadOnly(True);self.output.setMaximumBlockCount(5000);self.output.setFont(code_font(size=10));self.output.setAccessibleName('Журнал запуска тестов');box.addWidget(self.output,1)
        self.dock=window.dock('tests','Тесты',self.panel,Qt.DockWidgetArea.LeftDockWidgetArea);window.tabifyDockWidget(window.docks['project'],self.dock);self.dock.hide()

    def show(self):self.dock.show();self.dock.raise_()
    def trusted(self):
        root=str(Path(self.window.project).resolve());trusted=self.window.data['trusted_test_projects']
        if root in trusted:return True
        answer=QMessageBox.warning(self.window,'Доверить запуск тестов?','Discovery импортирует и может выполнить код проекта. Разрешить запуск Python в этом проекте?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if answer!=QMessageBox.StandardButton.Yes:return False
        trusted.append(root);del trusted[:-32];self.window.settings.save();return True
    def start(self,action,ids=None):
        if not self.trusted():self.status.setText('Запуск отменён · код проекта не выполнялся.');return
        if self.service.job is not None:self.status.setText('Операция тестов уже выполняется.');return
        try:self.run_id=self.service.start(action,root=self.window.project,interpreter=self.window.interpreter,framework=self.framework.currentText(),ids=ids)
        except (OSError,ValueError,RuntimeError,TestBusy) as exc:self.status.setText(str(exc));return
        self.action=action;self.results={};self._unknown_results=False;self.output.clear();self.source_revisions=self._source_snapshot() if action=='run' else {}
        if action=='discover':self.records=[];self.status.setText('Обнаружение выполняет доверенный код проекта…')
        else:
            selected=set(ids or self.model.by_id)
            for identity in selected:
                node=self.model.by_id.get(identity)
                if node is not None:self.model.update_record({'test_id':identity,'status':'running'})
            self.status.setText('Выполняются тесты · '+self.framework.currentText()+'…')
    def discover(self):self.start('discover')
    def run_all(self):self.start('run')
    def run_selected(self):
        record=self.model.record(self.tree.currentIndex());self.start('run',[record['test_id']]) if record else self.status.setText('Выбери конкретный тест.')
    def favorites(self):return self.window.data['test_favorites'].setdefault(str(Path(self.window.project).resolve()),[])
    def toggle_favorite(self):
        record=self.selected()
        if not record:self.status.setText('Выбери конкретный тест.');return
        items=self.favorites();identity=record['test_id']
        if identity in items:items.remove(identity);state='убран из'
        else:items.append(identity);del items[:-1000];state='добавлен в'
        self.window.settings.save();self.status.setText(identity+' · '+state+' избранного набора.')
    def run_favorites(self):
        available=[identity for identity in self.favorites() if identity in self.model.by_id]
        self.start('run',available) if available else self.status.setText('В этом проекте нет доступных избранных тестов.')
    def rerun_failed(self):self.start('run',self.failed) if self.failed else self.status.setText('Нет упавших тестов для повтора.')
    def cancel(self):
        if self.service.cancel():self.status.setText('Останавливаем собственное дерево процесса тестов…')
    def project_changed(self):
        self.service.cancel();self.run_id=None;self.action=None;self.records=[];self.results={};self.failed=[];self.source_revisions={};self.model.reset_records([]);self.refresh_history()
        self.status.setText('Проект изменён · discovery не запускается автоматически.')
    def _source_digest(self,path):
        try:
            data=path.read_bytes()
            if len(data)>4*1024*1024:return 'large:'+str(path.stat().st_mtime_ns)+':'+str(len(data))
            return hashlib.sha256(data).hexdigest()
        except OSError:return None
    def _source_snapshot(self):
        root=Path(self.window.project);snapshot={}
        for node in self.model.by_id.values():
            relative=node.record.get('source_path')
            if relative and relative not in snapshot:snapshot[relative]=self._source_digest(root/relative)
        return snapshot
    def _mark_source_revisions(self):
        root=Path(self.window.project);changed=[]
        for relative,revision in self.source_revisions.items():
            if self._source_digest(root/relative)!=revision:changed.append(relative)
        if not changed:return []
        changed_set=set(changed)
        for record in self.results.values():
            if record.get('source_path') in changed_set:
                record['source_revision']=revision=self.source_revisions.get(record['source_path'])
                record['source_changed']=True
                self.model.update_record(record)
        return changed
    def selected(self):return self.model.record(self.tree.currentIndex())
    def open_test(self,*_):
        record=self.selected()
        if record and record.get('source_path'):self.window.open_location(str(Path(self.window.project)/record['source_path']),record.get('line') or 1)
    def show_traceback(self):
        record=self.selected()
        if record:self.output.setPlainText(record.get('traceback') or record.get('message','Для этого результата traceback отсутствует.'))
    def copy_output(self):QApplication.clipboard().setText(self.output.toPlainText())
    def refresh_history(self):
        self.history.clear();root=str(Path(self.window.project).resolve())
        for item in self.window.data['test_runs']:
            if item.get('project')==root:self.history.addItem(f"{item.get('framework','?')} · {item.get('count',0)} тестов · проблем {item.get('problems',0)}",item)
    def poll(self):
        if self.closed:return
        for event in self.service.drain():
            message=event.message
            if message.get('run_id')!=self.run_id:continue
            payload=message.get('payload',{});status=message.get('status')
            if status=='partial':
                if 'tests' in payload:
                    self.records.extend(payload['tests'][:max(0,10000-len(self.records))]);self.status.setText(f'Обнаружено {len(self.records)}…')
                if 'collection_error' in payload:self.output.appendPlainText(payload['collection_error'])
                if 'result' in payload:
                    record=payload['result'];self.results[record['test_id']]=record
                    if record['test_id'] not in self.model.by_id:self.records.append(dict(record));self._unknown_results=True
                    else:self.model.update_record(record)
            elif status in ('completed','failed','cancelled'):
                if event.stdout:self.output.appendPlainText(event.stdout)
                if event.stderr:self.output.appendPlainText(event.stderr)
                if event.output_truncated:self.output.appendPlainText('\n… журнал ограничен последними 256 КиБ каждого потока; структурированные результаты тестов сохранены полностью.')
                if self.action=='discover':self.model.reset_records(self.records);self.tree.expandToDepth(1)
                elif self._unknown_results:self.model.reset_records(self.records);self.tree.expandToDepth(1)
                if status=='cancelled':
                    for identity,node in self.model.by_id.items():
                        if node.record.get('status')=='running':self.model.update_record({'test_id':identity,'status':'cancelled'})
                elif status=='failed':
                    error=message.get('error') or {};self.output.appendPlainText(error.get('message','Ошибка test worker'))
                changed=self._mark_source_revisions() if self.action=='run' else []
                if changed:self.output.appendPlainText('\nИсходник изменён во время запуска: '+', '.join(changed[:8])+'. Результаты относятся к ревизии на момент старта и помечены как устаревшие.')
                value=payload;available=value.get('available',True)
                self.failed=[identity for identity,result in self.results.items() if result.get('status') in ('failed','error','xpass','timeout')]
                label='pytest не установлен в выбранном Python; автоустановки не было.' if not available else 'Отменено' if status=='cancelled' else 'Ошибка запуска' if status=='failed' else ('Обнаружено '+str(len(self.records)) if self.action=='discover' else f'Готово: {len(self.results)}, проблем: {len(self.failed)}')
                if changed:label+=' · исходник изменён, результаты прошлой ревизии'
                self.status.setText(label);self.action=None
                if status=='completed' and self.results:
                    self.window.data['test_runs'].insert(0,{'project':str(Path(self.window.project).resolve()),'framework':self.framework.currentText(),'time':int(time.time()),'count':len(self.results),'problems':len(self.failed)})
                    del self.window.data['test_runs'][12:];self.window.settings.save();self.refresh_history()
    def dispose(self):
        if self.closed:return
        self.closed=True;self.service.close();self.records.clear();self.results.clear()
