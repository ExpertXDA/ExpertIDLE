"""Restore editor tabs and persist the workspace at clean shutdown."""
from __future__ import annotations

from html import escape
from pathlib import Path
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from ..documents import Document
from ..recovery import RecoveryStore, SnapshotService


class WorkspaceSession:
    def __init__(self, window):
        self.window = window
        self.recovery = RecoveryStore(window.settings.directory)
        self.snapshots = SnapshotService(self.recovery)

        self.debounce = QTimer(window)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(650)
        self.debounce.timeout.connect(window.snapshot)
        self.safety = QTimer(window)
        self.safety.setInterval(5000)
        self.safety.timeout.connect(window.snapshot)
        self.safety.start()

    def capture(self, *, clean_exit=False):
        window = self.window
        documents = [editor.model.snapshot() for editor in window.editors()]
        self.snapshots.submit(documents, window.tabs.currentIndex(), clean_exit=clean_exit)

    def restore(self):
        window = self.window
        snapshot = self.recovery.load()
        if snapshot:
            clean_exit = snapshot.get('clean_exit') is True
            documents = snapshot['documents']
            if clean_exit or not any(doc.get('dirty') for doc in documents) or self.confirm_restore():
                active_editor = None
                active_index = snapshot.get('active', 0)
                for index, data in enumerate(documents):
                    try:
                        path_approved = not data.get('path') or self.confirm_path_access(data['path'])
                        editor = window.add_document(Document.restore(
                            data, reopen=clean_exit, path_approved=path_approved,
                        ))
                    except (OSError, ValueError, TypeError, KeyError) as exc:
                        window.error('Восстановление: ' + str(exc))
                        continue
                    if index == active_index:
                        active_editor = editor
                self.select_active(active_editor)
                return

            try:
                self.recovery.decline_current(f'declined-{int(time.time())}.json')
            except FileNotFoundError:
                pass
            except OSError as exc:
                window.error(exc)

        active_editor = None
        for path in window.data['files']:
            if path and self.confirm_path_access(path) and Path(path).is_file():
                editor = window.open_path(path)
                if path == window.data['active']:
                    active_editor = editor
        self.select_active(active_editor)

    def select_active(self, editor):
        if editor is not None:
            self.window.tabs.setCurrentWidget(editor)
            editor.setFocus()

    def confirm_restore(self):
        answer = QMessageBox.question(
            self.window,
            'Восстановление кода',
            'Найден снимок с несохранённым кодом. Восстановить вкладки? '
            'Исходные файлы не будут перезаписаны.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    def confirm_path_access(self, path):
        display_path = escape(ascii(path))
        answer = QMessageBox.question(
            self.window,
            'Доступ к файлу восстановления',
            '<p>Сохранённая сессия ссылается на файл:</p>'
            f'<pre>{display_path}</pre>'
            '<p>Разрешить чтение этого пути и сохранить связь вкладки с файлом? '
            'Для чистой вкладки текущее содержимое файла будет прочитано и может попасть '
            'в следующие снимки профиля. Разрешайте доступ только доверенному профилю.</p>'
            '<p>При отказе сохранённый текст откроется отдельным черновиком.</p>',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def confirm_close(self):
        window = self.window
        if not any(editor.model.dirty for editor in window.editors()):
            return True

        box = QMessageBox(window)
        box.setWindowTitle('Несохранённый код')
        box.setText(
            'Сохрани изменения в файлы или оставь их в сессии ExpertIDLE. '
            'Вкладки откроются при следующем запуске.'
        )
        save = box.addButton('Сохранить все', QMessageBox.ButtonRole.AcceptRole)
        recover = box.addButton('Выйти с черновиками', QMessageBox.ButtonRole.ActionRole)
        cancel = box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        return clicked is recover or (clicked is save and window.save_all())

    def persist(self):
        window = self.window
        active = window.tabs.currentWidget()
        active_path = active.model.file.path if active is not None else None
        paths = (editor.model.file.path for editor in window.editors())
        window.data.update(
            files=[str(path) for path in paths if path],
            project=str(window.project),
            interpreter=window.interpreter,
            active=str(active_path) if active_path else '',
            qt_state=bytes(window.saveState(3).toBase64()).decode(),
            qt_geometry=bytes(window.saveGeometry().toBase64()).decode(),
            window_maximized=window.isMaximized(),
        )
        window.settings.save()
        self.capture(clean_exit=True)
        self.snapshots.flush(timeout=8)

    def stop_timers(self):
        self.debounce.stop()
        self.safety.stop()
