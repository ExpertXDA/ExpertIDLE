"""Native Qt update UI. The existing isolated installer worker remains authoritative.

This window runs from the old private Qt runtime, after the editor has closed.
It does not delete runtimes or the previous release, and does not host user code.
"""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PySide6.QtCore import Qt, QTimer, QRectF, Property, QUrl
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QDesktopServices
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QMessageBox
from .design import C, Motion, Button, Brand, app_icon, ElidedLabel
from ..distribution import discard_staged_archive, inspect_archive, load_state, stage_archive, verify_directory
from ..storage import config_directory, Settings


class UpdateProgress(QFrame):
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;self._progress=0.;self.failed=False;self.setFixedHeight(22)
    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=max(0.,min(100.,value));self.update()
    progress=Property(float,getProgress,setProgress)
    def set_value(self,value):self.motion.animate(self,b'progress',float(value),220)
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(0,7,self.width(),7);painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(T('detail.283346')));painter.drawRoundedRect(rect,3.5,3.5)
        gradient=QLinearGradient(rect.topLeft(),rect.topRight());gradient.setColorAt(0,QColor(C['pink'] if self.failed else C['cyan']));gradient.setColorAt(1,QColor(C['pink'] if self.failed else C['violet']))
        painter.setBrush(gradient);fill=QRectF(rect);fill.setWidth(rect.width()*self._progress/100);painter.drawRoundedRect(fill,3.5,3.5);painter.end()


def process_alive(pid:int)->bool:
    if pid<=0:return False
    if os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong];kernel.OpenProcess.restype=ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong];kernel.WaitForSingleObject.restype=ctypes.c_ulong
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=kernel.OpenProcess(0x100000,False,pid)
        if not handle:return ctypes.get_last_error()==5  # access denied: not evidence of exit
        try:return kernel.WaitForSingleObject(handle,0)==258
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True


class UpdateDialog(QDialog):
    def __init__(self,package:Path,destination:Path,base_python:Path,*,wait_pid=0,package_sha256=None,cleanup_package=False,parent=None):
        super().__init__(parent);self.package=Path(package);self.destination=Path(destination);self.base_python=Path(base_python)
        self.package_sha256=package_sha256;self.cleanup_package=bool(cleanup_package)
        if self.package.is_file() and self.package_sha256 is None:
            self.package,self.package_sha256=stage_archive(self.package);self.cleanup_package=True
        self.wait_pid=int(wait_pid);self.motion=Motion();self.worker=None;self.log_handle=None;self.completed=False;self.started=False;self.failure=''
        self.setWindowTitle('Обновление ExpertIDLE');self.setWindowIcon(app_icon());self.setMinimumSize(650,470);self.resize(720,520)
        try:
            if self.package.is_file():info=inspect_archive(self.package,expected_sha256=self.package_sha256)
            elif self.package_sha256 is not None:raise ValueError('Контрольная сумма задана не для файла пакета')
            else:info=verify_directory(self.package)
        except Exception:
            self._discard_package();raise
        self.target_version=info['version'];self.old=load_state(self.destination) or {}
        self.profile=config_directory();self.profile.mkdir(parents=True,exist_ok=True)
        self.motion.configure(Settings(self.profile).data)
        from .native_backdrop import attach
        attach(self,Settings(self.profile).data)
        theme_styles(self, lambda: 'QDialog{background:transparent;}')
        import uuid
        self.status_path=self.profile/('update-'+uuid.uuid4().hex+'.json');self.log_path=self.profile/'install.log'
        root=QVBoxLayout(self);root.setContentsMargins(28,25,28,22);root.setSpacing(17)
        header=QHBoxLayout();brand=Brand();brand.setFixedSize(46,46);header.addWidget(brand);labels=QVBoxLayout()
        heading=QLabel('Обновление ExpertIDLE');theme_styles(heading, lambda: 'font-size:23px;font-weight:600;');labels.addWidget(heading)
        sub=QLabel('Установка новой версии');sub.setObjectName('subtitle');labels.addWidget(sub);header.addLayout(labels,1);root.addLayout(header)
        versions=QFrame();versions.setObjectName('setting_card');row=QHBoxLayout(versions);row.setContentsMargins(17,16,17,16)
        old=QLabel(self.old.get('version','Первая установка'));theme_styles(old, lambda: TSS('color:#ACB2CD;font-size:14px;'));row.addWidget(old,1)
        arrow=QLabel('→');theme_styles(arrow, lambda: TSS('color:#79DFFF;font-size:20px;'));row.addWidget(arrow)
        target=QLabel(self.target_version);theme_styles(target, lambda: TSS('color:#79DFFF;font-size:18px;font-weight:600;'));target.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter);row.addWidget(target,1);root.addWidget(versions)
        text=QLabel('Настройки, раскладки, история консоли и несохранённые вкладки сохранятся. Предыдущая версия останется для отката.');text.setWordWrap(True);root.addWidget(text)
        self.path_label=ElidedLabel(str(self.destination));self.path_label.setToolTip(str(self.destination));root.addWidget(self.path_label)
        self.steps=QLabel('1  Проверка пакета     ·     2  Компоненты     ·     3  Установка');self.steps.setObjectName('subtitle');root.addWidget(self.steps)
        self.progress=UpdateProgress(self.motion);root.addWidget(self.progress)
        self.status=QLabel('Пакет проверен. Готово к обновлению.');self.status.setWordWrap(True);self.status.setMinimumHeight(45);root.addWidget(self.status)
        self.note=QLabel('Пакет не подписан. Устанавливайте обновления только из доверенного источника.');self.note.setWordWrap(True);self.note.setObjectName('subtitle');root.addWidget(self.note)
        root.addStretch();buttons=QHBoxLayout();logs=Button('Журнал установки',glyph='file',small=True,motion=self.motion);logs.flat=True;logs.clicked.connect(self.open_log);buttons.addWidget(logs);buttons.addStretch()
        self.cancel_button=Button('Отмена',motion=self.motion);self.cancel_button.clicked.connect(self.reject);buttons.addWidget(self.cancel_button)
        self.install_button=Button('Обновить',glyph='refresh',tone='cyan',motion=self.motion);self.install_button.primary=True;self.install_button.clicked.connect(self.start_or_open);buttons.addWidget(self.install_button);root.addLayout(buttons)
        self.timer=QTimer(self);self.timer.setInterval(150);self.timer.timeout.connect(self.poll)
        from .chrome import prepare_dialog
        from .surface_motion import SurfaceTransitions
        prepare_dialog(self,self.motion)
        self.surface_transitions=SurfaceTransitions(self,self.motion)
        self._final_done=False
        from .pane_motion import WindowTransition
        self.window_transition=WindowTransition(self);self.window_transition.prepare()
    def showEvent(self,event):
        super().showEvent(event)
        self.window_transition.open()
    def paintEvent(self,event):
        from .materials import paint_scene,paint_material
        from .native_backdrop import active,paint_native_tint
        painter=QPainter(self)
        if active(self):paint_native_tint(painter,self.rect())
        else:paint_scene(painter,self.rect(),self.motion)
        paint_material(painter,self.rect(),self.motion,raised=True,radius=0);painter.end()

    def start_or_open(self):
        if self.completed:
            launcher=self.destination/'ExpertIDLE.exe'
            if os.name=='nt':subprocess.Popen([str(launcher)],cwd=self.destination,creationflags=subprocess.CREATE_NO_WINDOW)
            self.accept();return
        if self.started:return
        self.started=True;self.deadline=time.monotonic()+30
        self.install_button.setEnabled(False);self.cancel_button.setEnabled(False);self.status.setText('Закрытие редактора…');self.timer.start();self.poll()
    def _spawn(self):
        source=Path(__file__).resolve().parents[2]
        command=[str(self.base_python),'-u',str(source/'windows/install_worker.py'),'--package',str(self.package),'--destination',str(self.destination),'--status',str(self.status_path)]
        if self.package_sha256:command.extend(['--package-sha256',self.package_sha256])
        if self.old.get('desktop_shortcut'):command.append('--desktop')
        env=os.environ.copy();env.update(PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
        self.log_handle=open(self.profile/'update-bootstrap.log','a',encoding='utf-8')
        try:self.worker=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=self.log_handle,stderr=subprocess.STDOUT,env=env,**({'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}))
        except OSError:
            self.log_handle.close();self.log_handle=None;raise
        self.status.setText('Подготовка обновления…');self.install_button.set_busy(True)
    def apply_status(self,data):
        message=str(data.get('message',''))[:3000];percent=max(0,min(100,int(data.get('percent',0))))
        self.status.setText(message);self.progress.set_value(percent)
        if data.get('status')=='error':self.failure=message;self.progress.failed=True;self.progress.update()
        phase=0 if percent<25 else 1 if percent<88 else 2
        names=['Проверка пакета','Компоненты','Установка'];parts=[]
        for index,name in enumerate(names):
            colour=C['cyan'] if index==phase else C['muted'];parts.append(f'<span style="color:{colour}">{index+1}  {name}</span>')
        self.steps.setText(' &nbsp; · &nbsp; '.join(parts))
    def poll(self):
        if self.worker is None:
            if process_alive(self.wait_pid):
                if time.monotonic()>self.deadline:self.finish_error('Редактор ещё работает. Закройте его и повторите обновление.')
                return
            try:self._spawn()
            except OSError as exc:self.finish_error(str(exc));return
        if self.status_path.is_file():
            try:self.apply_status(json.loads(self.status_path.read_text(encoding='utf-8')))
            except (OSError,ValueError,TypeError):pass
        code=self.worker.poll()
        if code is None:return
        self.timer.stop();self.install_button.set_busy(False);self.cancel_button.setEnabled(True)
        if self.log_handle:self.log_handle.close();self.log_handle=None
        self.worker=None
        if code==0:
            self.completed=True;self.progress.failed=False;self.progress.set_value(100);self.status.setText('Обновление установлено. Можно открыть ExpertIDLE.')
            self.install_button.setText('Открыть ExpertIDLE');self.install_button.glyph='play';self.install_button.setEnabled(True);self.cancel_button.setText('Закрыть')
        else:self.finish_error(self.failure or 'Не удалось завершить обновление. Подробности в журнале установки.')
    def finish_error(self,message):
        self.timer.stop();self.started=False;self.failure=str(message);self.status.setText(str(message));self.progress.failed=True;self.progress.update()
        self.install_button.set_busy(False);self.install_button.setText('Повторить');self.install_button.setEnabled(True);self.cancel_button.setEnabled(True)
    def open_log(self):
        path=self.log_path  # Stay on the installer log even before its first write.
        from .log_viewer import LogViewer
        old=getattr(self,'log_viewer',None)
        if old is not None and old.isVisible():old.raise_();old.activateWindow();return
        self.log_viewer=LogViewer(path,self,motion=self.motion);self.log_viewer.show()
    def _discard_package(self):
        if not self.cleanup_package:return
        self.cleanup_package=False
        try:discard_staged_archive(self.package)
        except OSError:pass
    def reject(self):
        if (self.worker is not None and self.worker.poll() is None) or (self.started and not self.completed and not self.failure):return
        super().reject()
    def done(self,result):
        if (self.worker is not None and self.worker.poll() is None) or (self.started and not self.completed and not self.failure):return
        transition=getattr(self,'window_transition',None)
        if transition is not None and transition.closing:return
        if not self._final_done and transition is not None:
            if transition.closing:return
            self._final_done=True
            if transition.close_after(lambda:self.done(result)):return
        self.timer.stop()
        if hasattr(self,'log_viewer'):self.log_viewer.reject()
        self.surface_transitions.finish_all();self.surface_transitions.dispose()
        self.motion.set_reduced(True)
        try:self.status_path.unlink(missing_ok=True)
        except OSError:pass
        self._discard_package()
        super().done(result)
    def closeEvent(self,event):
        if (self.worker is not None and self.worker.poll() is None) or (self.started and not self.completed and not self.failure):event.ignore();return
        self.reject();event.ignore()
