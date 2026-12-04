"""Explicit local update/rollback UI. No automatic downloads or remote feed."""
import os
from pathlib import Path
import subprocess
import sys
from PySide6.QtWidgets import QFileDialog,QMessageBox
from ..distribution import inspect_archive,load_state


def installed_root(window):
    root=os.environ.get('EXPERTIDLE_INSTALL_ROOT')
    if not root:
        QMessageBox.information(window,'Обновление ExpertIDLE','Сначала установите ExpertIDLE через ExpertIDLE-Setup.exe. После установки обновления доступны здесь.');return None
    return Path(root)


def install_update(window):
    root=installed_root(window)
    if root is None:return
    path,_=QFileDialog.getOpenFileName(window,'Установить обновление','','Обновления ExpertIDLE (*.eidupdate)')
    if not path:return
    try:info=inspect_archive(Path(path))
    except Exception as exc:QMessageBox.critical(window,'Не удалось проверить обновление',str(exc));return
    answer=QMessageBox.question(window,'Обновление ExpertIDLE',f"Установить ExpertIDLE {info['version']}?\n\nРедактор будет закрыт. Настройки и вкладки сохранятся. Предыдущая версия останется для отката.\n\nПакет содержит исполняемый код. Устанавливайте только обновления из доверенного источника. Контрольные суммы не заменяют цифровую подпись.")
    if answer!=QMessageBox.StandardButton.Yes:return
    if os.name!='nt':QMessageBox.information(window,'Обновление','Графический установщик предназначен для Windows. На Linux используйте windows/install_worker.py с параметрами из docs/INSTALLATION.md.');return
    release=Path(__file__).resolve().parents[2]
    try:
        # Check the launcher before closing the user's workspace.
        runtime=Path(sys.executable)
        gui_python=runtime.with_name('pythonw.exe')
        if not gui_python.is_file():raise OSError('В окружении редактора не найден pythonw.exe. Восстановите установку через Setup.')
        state=load_state(root) or {}
        base=state.get('base_python') or os.environ.get('EXPERTIDLE_BASE_PYTHON')
        if not base:raise OSError('Не найден базовый Python установленной версии.')
        if not (release/'windows/update_ui.py').is_file():raise OSError('Не найден модуль обновления.')
        # closeEvent offers save/recovery and may cancel; worker waits for our PID.
        if not window.close():return
        subprocess.Popen([str(gui_python),str(release/'windows/update_ui.py'),'--package',path,'--destination',str(root),
            '--base-python',base,'--wait-pid',str(os.getpid()),'--auto-start'],creationflags=subprocess.CREATE_NO_WINDOW,cwd=str(release))
    except OSError as exc:QMessageBox.critical(None,'Обновление',str(exc))


def rollback_update(window):
    root=installed_root(window)
    if root is None:return
    state=load_state(root)
    if not state or not state.get('previous'):QMessageBox.information(window,'Откат версии','Предыдущей версии пока нет. Она появится после первого обновления.');return
    if QMessageBox.question(window,'Откат версии','Вернуться к версии '+state['previous']['version']+'?\nРедактор перезапустится. Пользовательские файлы не изменятся.')!=QMessageBox.StandardButton.Yes:return
    if os.name!='nt':QMessageBox.information(window,'Откат','На Linux используйте launcher --rollback.');return
    if not window.close():return
    try:subprocess.Popen([str(root/'ExpertIDLE.exe'),'--rollback'],creationflags=subprocess.CREATE_NO_WINDOW,cwd=str(root))
    except OSError as exc:QMessageBox.critical(None,'Откат',str(exc))
