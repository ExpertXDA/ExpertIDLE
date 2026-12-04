"""Explicit Python environment and package management dialog."""
from __future__ import annotations

from pathlib import Path
import sys
from PySide6.QtCore import QObject,Signal,Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QTabWidget,QWidget,QTreeWidget,QTreeWidgetItem,
    QLineEdit,QPlainTextEdit,QFileDialog,QMessageBox)

from .design import Button,app_icon,code_font
from ..environment_service import EnvironmentService,EnvironmentBusy


class EnvironmentManager(QObject):
    ready=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.closed=False;self.run_id=None;self.operation=None;self.pending={}
        self.service=EnvironmentService(notify=self.ready.emit);self.ready.connect(self.poll,Qt.ConnectionType.QueuedConnection)
        self.dialog=QDialog(window);self.dialog.setWindowTitle('Окружения Python');self.dialog.setWindowIcon(app_icon());self.dialog.resize(920,680);self.dialog.setMinimumSize(720,520)
        missing=getattr(window,'_missing_interpreter',None)
        initial=('Ранее выбранный Python недоступен: '+missing+'\nВременно используется '+window.interpreter+' · выбери доступный интерпретатор.' if missing else 'Ничего не запускается до явной команды.')
        root=QVBoxLayout(self.dialog);self.status=QLabel(initial);self.status.setWordWrap(True);root.addWidget(self.status)
        self.tabs=QTabWidget();root.addWidget(self.tabs,1)
        self.interpreters=QTreeWidget();self.interpreters.setHeaderLabels(['Python','Версия','Архитектура']);self.interpreters.setColumnWidth(0,520)
        self.tabs.addTab(self._page(self.interpreters,[('Найти Python',self.discover),('Активировать',lambda:self.activate(self.interpreters))]),'Интерпретаторы')
        env=QWidget();v=QVBoxLayout(env);self.environments=QTreeWidget();self.environments.setHeaderLabels(['Окружение','Python','Состояние']);self.environments.setColumnWidth(0,390);v.addWidget(self.environments,1)
        row=QHBoxLayout();self.target=QLineEdit('.venv');self.target.setAccessibleName('Каталог нового окружения');row.addWidget(self.target,1)
        for text,callback in [('Обновить',self.refresh_envs),('Создать',self.create),('Активировать',lambda:self.activate(self.environments)),('Удалить',self.delete)]:
            b=Button(text,small=True,motion=window.motion);b.clicked.connect(callback);row.addWidget(b)
        v.addLayout(row);self.tabs.addTab(env,'Окружения')
        packages=QWidget();v=QVBoxLayout(packages);self.packages=QTreeWidget();self.packages.setHeaderLabels(['Пакет','Версия']);v.addWidget(self.packages,1)
        row=QHBoxLayout();self.package=QLineEdit();self.package.setPlaceholderText('Имя пакета или name==version');row.addWidget(self.package,1)
        for text,callback in [('Обновить список',self.list_packages),('Установить',lambda:self.pip('install')),('Обновить пакет',lambda:self.pip('upgrade')),('Удалить пакет',lambda:self.pip('uninstall')),('Локальный wheel…',self.wheel)]:
            b=Button(text,small=True,motion=window.motion);b.clicked.connect(callback);row.addWidget(b)
        v.addLayout(row);row=QHBoxLayout()
        for text,callback in [('Показать requirements',self.read_requirements),('Установить requirements',self.install_requirements)]:
            b=Button(text,small=True,motion=window.motion);b.clicked.connect(callback);row.addWidget(b)
        row.addStretch();v.addLayout(row);self.tabs.addTab(packages,'Пакеты')
        journal=QWidget();v=QVBoxLayout(journal);self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumBlockCount(5000);self.log.setFont(code_font(size=10));v.addWidget(self.log);self.tabs.addTab(journal,'Журнал')
        row=QHBoxLayout();self.cancel=Button('Отменить операцию',small=True,motion=window.motion);self.cancel.clicked.connect(self.stop);row.addWidget(self.cancel);row.addStretch();close=Button('Закрыть',motion=window.motion);close.clicked.connect(self.dialog.hide);row.addWidget(close);root.addLayout(row)

    def _page(self,tree,buttons):
        page=QWidget();box=QVBoxLayout(page);box.addWidget(tree,1);row=QHBoxLayout()
        for text,callback in buttons:
            button=Button(text,small=True,motion=self.window.motion);button.clicked.connect(callback);row.addWidget(button)
        row.addStretch();box.addLayout(row);return page
    def show(self):self.dialog.show();self.dialog.raise_();self.dialog.activateWindow()
    def start(self,operation,*,interpreter=None,payload=None,timeout=600):
        try:self.run_id=self.service.start(operation,root=self.window.project,interpreter=interpreter or self.window.interpreter,payload=payload,timeout=timeout)
        except (OSError,ValueError,RuntimeError,EnvironmentBusy) as exc:self.status.setText(str(exc));return False
        self.operation=operation;self.pending=dict(payload or {});self.status.setText('Выполняется: '+operation+'…');return True
    def discover(self):self.start('discover',interpreter=sys.executable,payload={'candidates':[self.window.interpreter]},timeout=90)
    def refresh_envs(self):self.start('venvs',interpreter=sys.executable,timeout=60)
    def create(self):
        raw=self.target.text().strip() or '.venv';target=(Path(self.window.project)/raw).resolve()
        if target==Path(self.window.project).resolve() or not target.is_relative_to(Path(self.window.project).resolve()):self.status.setText('Окружение должно находиться внутри проекта.');return
        self.start('create',interpreter=self.window.interpreter,payload={'target':str(target)},timeout=900)
    def selected_data(self,tree):return tree.currentItem().data(0,Qt.ItemDataRole.UserRole) if tree.currentItem() else None
    def activate(self,tree):
        data=self.selected_data(tree);path=data.get('python') if data else None
        if not path or not Path(path).is_file():self.status.setText('Выбери доступный Python.');return
        if self.window.kernel.state in ('busy','input','starting'):
            if QMessageBox.warning(self.dialog,'Сменить Python?','Текущий REPL занят и будет остановлен. Черновик ввода останется в редакторе. Продолжить?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return
        try:self.window.set_interpreter(path)
        except (OSError,ValueError) as exc:self.status.setText(str(exc));return
        self.status.setText('Активирован '+path)
    def list_packages(self):self.start('pip_list',timeout=180)
    def confirm_pip(self,text):return QMessageBox.warning(self.dialog,'Запуск pip',text+'\nPip может выполнять build scripts и частично изменить окружение при сбое.',QMessageBox.StandardButton.Ok|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Ok
    def pip(self,action,argument=None):
        argument=(argument if argument is not None else self.package.text()).strip()
        if not argument:self.status.setText('Укажи пакет.');return
        if self.confirm_pip(('Удалить ' if action=='uninstall' else 'Изменить установку ') + argument):self.start('pip',payload={'action':action,'argument':argument},timeout=1800)
    def wheel(self):
        path,_=QFileDialog.getOpenFileName(self.dialog,'Локальный wheel',str(self.window.project),'Python wheel (*.whl)')
        if path:self.pip('install',path)
    def read_requirements(self):self.start('requirements',interpreter=sys.executable,timeout=30)
    def install_requirements(self):
        path=Path(self.window.project)/'requirements.txt'
        if not path.is_file():self.status.setText('requirements.txt не найден.');return
        if self.confirm_pip('Установить зависимости из '+str(path)):self.start('pip',payload={'action':'requirements','argument':str(path)},timeout=1800)
    def delete(self):
        data=self.selected_data(self.environments);target=data.get('path') if data else None
        if not target:self.status.setText('Выбери окружение.');return
        if QMessageBox.warning(self.dialog,'Удалить окружение?',target+'\nБудет удалён только выбранный распознанный venv внутри проекта.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Yes:
            self.start('delete',interpreter=sys.executable,payload={'target':target,'protected':self.window.interpreter},timeout=300)
    def stop(self):
        if self.service.cancel():self.status.setText('Останавливаем собственное дерево процесса. Pip мог изменить часть пакетов.')
    def project_changed(self):
        self.service.cancel();self.run_id=None;self.operation=None;self.pending={};self.interpreters.clear();self.environments.clear();self.packages.clear()
        self.status.setText('Проект изменён · операции не запускаются автоматически.')
    def fill_interpreters(self,items):
        self.interpreters.clear()
        for data in items:
            item=QTreeWidgetItem([data['path'],data['version'],data['architecture']]);item.setData(0,Qt.ItemDataRole.UserRole,{'python':data['path']});self.interpreters.addTopLevelItem(item)
    def fill_envs(self,items):
        self.environments.clear()
        for data in items:
            item=QTreeWidgetItem([data['path'],data.get('python') or '—','не завершено' if data['incomplete'] else 'готово' if data['available'] else 'повреждено']);item.setData(0,Qt.ItemDataRole.UserRole,data);self.environments.addTopLevelItem(item)
    def poll(self):
        if self.closed:return
        for event in self.service.drain():
            message=event.message
            if message.get('run_id')!=self.run_id or message.get('status') not in ('completed','failed','cancelled'):continue
            status=message['status'];value=message.get('payload',{});operation=self.operation;self.operation=None
            if event.stdout:self.log.appendPlainText(event.stdout)
            if event.stderr:self.log.appendPlainText(event.stderr)
            if status=='completed':
                if operation=='discover':self.fill_interpreters(value.get('interpreters',[]))
                elif operation=='venvs':self.fill_envs(value.get('environments',[]))
                elif operation=='create':self.log.appendPlainText(value.get('output',''));self.window.set_interpreter(value['python']);self.refresh_envs()
                elif operation=='pip_list':
                    self.packages.clear()
                    for package in value.get('packages',[]):self.packages.addTopLevelItem(QTreeWidgetItem([package['name'],package['version']]))
                elif operation=='requirements':
                    self.log.clear()
                    for file in value.get('files',[]):self.log.appendPlainText('['+file['path']+']\n'+file['text'])
                    self.tabs.setCurrentIndex(3)
                elif operation=='pip':
                    self.log.appendPlainText(value.get('output',''));self.tabs.setCurrentIndex(3)
                    if value.get('partial_possible'):self.log.appendPlainText('\nОперация не завершена; пакеты могли измениться частично.')
                elif operation=='delete':self.refresh_envs()
                self.status.setText(('Pip завершился с ошибкой: возможны частичные изменения.' if operation=='pip' and not value.get('ok') else 'Готово: '+operation))
            elif status=='cancelled':
                self.status.setText('Операция отменена. Возможные частичные изменения показаны в журнале.')
                if operation=='create':self.refresh_envs()
            else:
                error=message.get('error') or {};self.status.setText(error.get('message','Ошибка операции окружения.'))
    def dispose(self):
        if self.closed:return
        self.closed=True;self.dialog.close();self.service.close()
