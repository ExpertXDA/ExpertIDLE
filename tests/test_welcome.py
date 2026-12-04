"""Real Qt start page and subprocess filesystem probe; isolated profiles only."""
from pathlib import Path
from dataclasses import replace
import json
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from expertidle.recent_projects import normalize, record, pin, remove
from expertidle.storage import Settings


class RecentProjectTests(unittest.TestCase):
    def test_bounded_history_order_favorites_and_explicit_removal(self):
        entries = []
        for index in range(15):entries = record(entries, f'project-{index}', now=index)
        self.assertEqual(len(entries), 12)
        entries = pin(entries, 'project-4', True)
        entries = record(entries, 'project-15', now=15)
        self.assertTrue(entries[0]['pinned']);self.assertTrue(entries[0]['path'].endswith('4'))
        entries = record(entries, 'project-4', now=20)
        self.assertEqual(len(entries), 12);self.assertTrue(entries[0]['pinned'])
        self.assertEqual(len(remove(entries, 'project-4')), 11)

    def test_malformed_entries_and_migration_never_touch_filesystem(self):
        with patch.object(Path, 'is_dir', side_effect=AssertionError('filesystem access')):
            self.assertEqual(normalize([None, {'path': '\0bad'}, {'path': 'ok', 'opened': float('nan')}]),
                             [{'path': 'ok', 'opened': 0, 'pinned': False}])
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory);root.joinpath('settings.json').write_text(json.dumps({'project': 'старый проект'}), encoding='utf-8')
                settings = Settings(root)
                self.assertEqual(settings.data['recent_projects'][0]['path'], 'старый проект')


class WelcomeGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from expertidle.qtui.design import apply_style
        cls.app = QApplication.instance() or QApplication([]);apply_style(cls.app)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ExpertIDLE Welcome ');self.root = Path(self.tmp.name)
        self.windows = [];self.errors = [];self.old_hook = sys.excepthook
        sys.excepthook = lambda typ, exc, tb: self.errors.append(str(exc))

    def tearDown(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtTest import QTest
        for window in self.windows:window.shutdown();window.hide();window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete);QTest.qWait(30)
        sys.excepthook = self.old_hook
        self.tmp.cleanup();self.assertEqual(self.errors, [])

    def window(self, settings=None):
        from expertidle.qtui.window import Window
        from PySide6.QtTest import QTest
        settings = settings or Settings(self.root / ('profile-' + str(len(self.windows))))
        settings.data['reduced_motion'] = True
        window = Window(settings);self.windows.append(window);window.resize(1450, 1000);window.show()
        window.window_transition.settle();QTest.qWait(30)
        return window

    def until(self, predicate, seconds=6):
        from PySide6.QtTest import QTest
        end = time.monotonic() + seconds
        while not predicate() and time.monotonic() < end:QTest.qWait(15)
        self.assertTrue(predicate(), self.errors)

    def test_clean_profile_has_start_actions_and_no_execution(self):
        window = self.window()
        self.assertEqual(window.editors(), []);self.assertIsNone(window.editor())
        self.assertIs(window.workspace_stack.currentWidget(), window.welcome)
        self.assertEqual(set(window.welcome.actions), {'new', 'open', 'folder', 'project', 'python', 'help'})
        self.assertIsNone(window.kernel.process)
        self.assertIsNone(window.workbench.thread.ident)
        self.assertIsNone(window.analysis.thread.ident)
        self.assertFalse(window.welcome.timer.isActive())
        self.assertEqual(window.welcome.manager.stats()['threads'], 0)

    def test_saved_session_opens_code_with_path_approval(self):
        from PySide6.QtWidgets import QMessageBox
        code = self.root / 'пример.py';code.write_text('answer = 42\n', encoding='utf-8')
        settings = Settings(self.root / 'profile');settings.data['files'] = [str(code)]
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as prompt:
            window = self.window(settings)
        self.assertEqual(prompt.call_count, 1)
        self.assertIsNone(window.welcome);self.assertEqual(window.editor().toPlainText(), 'answer = 42\n')

    def test_saved_session_declines_path_without_disk_read(self):
        from expertidle.storage import TextFile
        from PySide6.QtWidgets import QMessageBox
        code = self.root / 'secret.py';code.write_text('victim_secret = 42\n', encoding='utf-8')
        settings = Settings(self.root / 'profile');settings.data['files'] = [str(code)]
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as prompt, \
             patch.object(TextFile, 'load', side_effect=AssertionError('unapproved disk read')):
            window = self.window(settings)
        self.assertEqual(prompt.call_count, 1);self.assertEqual(window.editors(), [])
        self.assertIsNotNone(window.welcome);self.assertEqual(code.read_text(encoding='utf-8'), 'victim_secret = 42\n')

    def test_dirty_recovery_precedes_welcome_and_preserves_disk(self):
        from expertidle.documents import Document
        from expertidle.recovery import RecoveryStore
        from PySide6.QtWidgets import QMessageBox
        code = self.root / 'код.py';code.write_text('original = 1\n', encoding='utf-8')
        document = Document.load(code);document.text = 'unsaved = 2\n'
        settings = Settings(self.root / 'profile')
        RecoveryStore(settings.directory).save([document.snapshot()], 0)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as prompt:
            window = self.window(settings)
        self.assertTrue(prompt.called);self.assertIsNone(window.welcome)
        self.assertEqual(window.editor().toPlainText(), 'unsaved = 2\n')
        self.assertTrue(window.editor().model.dirty)
        self.assertEqual(code.read_text(encoding='utf-8'), 'original = 1\n')

    def test_clean_recovery_declines_path_without_copying_local_text(self):
        from expertidle.recovery import RecoveryStore
        from expertidle.storage import TextFile
        from PySide6.QtWidgets import QMessageBox

        secret = self.root / 'secret.txt';secret.write_text('victim secret', encoding='utf-8')
        settings = Settings(self.root / 'profile')
        document = {'id':'crafted','path':str(secret),'text':'supplied text','saved_text':'supplied text',
                    'title':'supplied.txt','encoding':'utf-8','newline':'\n','fingerprint':None,
                    'cursor':0,'pinned':False,'dirty':False,'recovery_origin':None}
        RecoveryStore(settings.directory).save([document], 0, clean_exit=True)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as prompt, \
             patch.object(TextFile, 'load', side_effect=AssertionError('unapproved disk read')):
            window = self.window(settings)
        window.snapshot();window.snapshots.flush()
        persisted = window.recovery.load()['documents'][0]
        self.assertEqual(prompt.call_count, 1);self.assertIsNone(window.editor().model.file.path)
        self.assertEqual(window.editor().toPlainText(), 'supplied text')
        self.assertNotIn('victim secret', json.dumps(persisted));self.assertEqual(secret.read_text(encoding='utf-8'), 'victim secret')

    def test_normal_exit_reopens_tabs_drafts_and_active_cursor_with_path_approval(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QMessageBox
        from PySide6.QtTest import QTest

        profile = self.root / 'profile'
        project = self.root / 'workspace'
        project.mkdir()
        clean = project / 'clean.py'
        clean.write_text('value = 1\n', encoding='utf-8')
        closed = project / 'closed.py'
        closed.write_text('gone = True\n', encoding='utf-8')
        draft_path = project / 'draft.py'
        draft_path.write_text('value = 3\n', encoding='utf-8')
        window = self.window(Settings(profile))
        window.set_project(project)
        first = window.open_path(clean)
        unused = window.open_path(closed)
        window.close_tab(window.tabs.indexOf(unused))
        second = window.open_path(draft_path)
        second.setPlainText('value = 99\n')
        scratch = window.new_file()
        scratch.setPlainText('🐍 = "черновик"\nanswer = 42\n')
        scratch.model.pinned = True
        scratch.go_to(2, 4)
        window.tabs.tabBar().moveTab(window.tabs.indexOf(scratch), 1)
        expected_order = [editor.model.identity for editor in (first, scratch, second)]
        cursor = scratch.model.cursor
        window.docks['project'].hide()

        def keep_drafts():
            dialog = self.app.activeModalWidget()
            next(button for button in dialog.buttons() if button.text() == 'Выйти с черновиками').click()

        QTimer.singleShot(20, keep_drafts)
        self.assertTrue(window.close())
        from expertidle.recovery import RecoveryStore
        stored = RecoveryStore(profile)
        try:
            self.assertTrue(stored.load()['clean_exit'])
        finally:
            stored.close()
        clean.write_text('value = 2\n', encoding='utf-8')
        draft_path.write_text('external = 4\n', encoding='utf-8')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as prompt:
            restored = self.window(Settings(profile))
        QTest.qWait(20)
        first, scratch, second = restored.editors()
        self.assertEqual([editor.model.identity for editor in restored.editors()], expected_order)
        self.assertIs(restored.editor(), scratch)
        self.assertEqual(scratch.model.cursor, cursor)
        self.assertTrue(scratch.model.pinned)
        self.assertIn('черновик', scratch.toPlainText())
        self.assertEqual(first.toPlainText(), 'value = 2\n')
        self.assertFalse(first.model.dirty)
        self.assertIsNone(second.model.file.path)
        self.assertEqual(second.model.recovery_origin, str(draft_path))
        self.assertEqual(second.toPlainText(), 'value = 99\n')
        self.assertEqual(draft_path.read_text(encoding='utf-8'), 'external = 4\n')
        self.assertEqual(prompt.call_count, 2)
        self.assertEqual(restored.project, project)
        self.assertTrue(restored.docks['project'].isHidden())
        self.assertIsNone(restored.kernel.process)

    def test_manual_welcome_and_escape_preserve_same_dirty_buffer(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        window = self.window();editor = window.new_file();editor.insertPlainText('черновик = 7\n')
        action = next(a for a in window.menuBar().actions()[0].menu().actions() if a.text() == 'Стартовый экран')
        action.trigger();action.trigger()
        self.assertEqual(len(window.editors()), 1);self.assertIsNone(window.editor())
        QTest.keyClick(window.welcome.actions['new'], Qt.Key.Key_Escape)
        self.assertIs(window.editor(), editor);self.assertEqual(editor.toPlainText(), 'черновик = 7\n')
        self.assertTrue(editor.model.dirty)
        window.show_welcome();window.open_path(self.root / 'does-not-exist.py')
        self.assertEqual(len(window.editors()), 1)

    def test_compact_page_reflows_without_hiding_actions_horizontally(self):
        from PySide6.QtTest import QTest
        window = self.window();window.resize(1000, 1000);QTest.qWait(30)
        page = window.welcome
        self.assertEqual(page._columns, 1)
        from PySide6.QtWidgets import QScrollArea
        viewport = page.findChild(QScrollArea).viewport()
        for button in page.actions.values():
            bounds = button.mapTo(viewport, button.rect().topLeft())
            self.assertGreaterEqual(bounds.x(), 0)
            self.assertLessEqual(bounds.x() + button.width(), viewport.width())
            required = button.fontMetrics().horizontalAdvance(button.text()) + 49
            if button.shortcut:required += button.fontMetrics().horizontalAdvance(button.shortcut) + 18
            self.assertGreaterEqual(button.width(), required)
        window.resize(1500, 1000);QTest.qWait(30)
        self.assertEqual(page._columns, 2)

    def test_real_probe_missing_unicode_pin_remove_and_no_project_execution(self):
        folder = self.root / 'Проект 🐍';folder.mkdir();sentinel = self.root / 'executed'
        for name in ('setup.py', 'conftest.py', '__init__.py'):
            folder.joinpath(name).write_text(f'from pathlib import Path\nPath({str(sentinel)!r}).touch()\n', encoding='utf-8')
        missing = self.root / 'переименован'
        settings = Settings(self.root / 'profile')
        settings.data['recent_projects'] = record(record([], str(missing)), str(folder))
        window = self.window(settings);page = window.welcome
        self.until(lambda: not page.timer.isActive())
        self.assertEqual(page.states[str(missing)], 'missing')
        self.assertEqual(page.states[str(folder)], 'available')
        self.assertFalse(page.cards[str(missing)][1].isEnabled());self.assertFalse(sentinel.exists())
        page.change_pin(str(folder), True);self.until(lambda: not page.timer.isActive())
        self.assertTrue(window.data['recent_projects'][0]['pinned'])
        loaded = Settings(settings.directory)
        self.assertTrue(loaded.data['recent_projects'][0]['pinned'])
        self.assertEqual(len(loaded.data['recent_projects']), 2)
        page.open_project(str(folder));self.until(lambda: not page.timer.isActive())
        self.assertEqual(window.project, folder.resolve());self.assertFalse(sentinel.exists())
        page.forget(str(missing));self.until(lambda: not page.timer.isActive())
        self.assertNotIn(str(missing), page.cards);self.assertTrue(folder.exists())

    def test_new_file_action_works_from_keyboard(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        window = self.window();button = window.welcome.actions['new'];button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Return)
        self.assertEqual(len(window.editors()), 1)
        self.assertIsNotNone(window.editor());self.assertEqual(window.editor().toPlainText(), '')

    def test_stalled_filesystem_probe_has_deadline_and_keeps_gui_responsive(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QTest
        window = self.window();page = window.welcome
        fixture = self.root / 'stalled_probe.py'
        fixture.write_text('import sys,time\nsys.path.insert(0,' + repr(str(Path(__file__).resolve().parents[1])) + ')\n'
            'from expertidle.worker_runtime import run_worker\ndef handler(message,channel):\n time.sleep(30)\n'
            'raise SystemExit(run_worker(handler))\n', encoding='utf-8')
        page.manager.worker_entry = str(fixture)
        page.manager.limits = replace(page.manager.limits, timeout_seconds=.5)
        window.data['recent_projects'] = record([], str(self.root / 'slow'))
        beats = [];timer = QTimer();timer.setInterval(20);timer.timeout.connect(lambda: beats.append(time.monotonic()));timer.start()
        started = time.monotonic()
        page.refresh();self.until(lambda: not page.timer.isActive());timer.stop()
        self.assertGreater(len(beats), 5)
        # This is the blocking-I/O/deadline scenario, not an input-to-pixel
        # benchmark. GUI timers must run while the operation is still pending;
        # total latency cannot approach the fixture's thirty-second sleep.
        self.assertGreater(len([beat for beat in beats if beat < time.monotonic() - .05]), 3)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(page.manager.stats()['active'], 0)
        self.assertEqual(page.states[str(self.root / 'slow')], 'unavailable')


if __name__ == '__main__':unittest.main()
