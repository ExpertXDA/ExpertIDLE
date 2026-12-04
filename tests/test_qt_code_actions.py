"""Real Qt proposals, owned static workers, explicit apply, Undo and stale guards."""
from pathlib import Path
import sys,tempfile,time,traceback,unittest
from unittest.mock import patch

from PySide6.QtCore import Qt,QTimer,QCoreApplication,QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication,QMenu
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.qtui.window import Window
from expertidle.qtui.design import apply_style
from expertidle.documents import Document
from expertidle.storage import Settings


class CodeActionsGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='ExpertIDLE code actions ');self.root=Path(self.tmp.name)
        settings=Settings(self.root/'profile');settings.data.update(reduced_motion=True,interpreter=sys.executable)
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda kind,value,tb:self.errors.append(''.join(traceback.format_exception(kind,value,tb)))
        self.window=Window(settings,restore=False);self.window.show();self.window.window_transition.settle()
        self.window.activateWindow();QTest.qWait(30)
    def tearDown(self):
        self.window.shutdown();self.window.hide();self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(30)
        sys.excepthook=self.old_hook;self.tmp.cleanup();self.assertEqual(self.errors,[])
    def until(self,predicate,seconds=20):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:QTest.qWait(15)
        self.assertTrue(predicate(),self.errors)
    def editor(self,source,line=1,column=0):
        editor=self.window.add_document(Document(text=source));editor.go_to(line,column);editor.analysis_timer.stop();return editor
    def review(self,*,usages=False):
        controller=self.window.code_actions();controller.show(usages=usages)
        dialog=next(d for d in controller.dialogs if d.active)
        self.until(lambda:not dialog.pending);return dialog
    def choose(self,dialog,kind):
        row=next(i for i,value in enumerate(dialog.actions) if value['kind']==kind);dialog.items.setCurrentRow(row)
    def test_start_and_idle_context_construction_have_no_workers(self):
        self.assertIsNone(self.window._code_actions);controller=self.window.code_actions()
        self.assertEqual(controller.manager.stats()['threads'],0);self.assertEqual(controller.manager.stats()['active'],0)
    def test_unused_multi_import_diff_cancel_apply_and_one_undo(self):
        source='from math import sqrt, sin\nprint(sqrt(4))\n';editor=self.editor(source)
        dialog=self.review();self.choose(dialog,'unused-import');self.assertIn('sin',dialog.diff.toPlainText());dialog.reject()
        self.assertEqual(editor.toPlainText(),source)
        dialog=self.review();self.choose(dialog,'unused-import');QTest.mouseClick(dialog.apply_button,Qt.MouseButton.LeftButton)
        self.assertEqual(editor.toPlainText(),'from math import sqrt\nprint(sqrt(4))\n');self.assertTrue(editor.model.dirty)
        editor.undo();self.assertEqual(editor.toPlainText(),source)
    def test_file_apply_verifies_fingerprint_without_writing_disk_and_preserves_crlf(self):
        path=self.root/'пример.py';raw='from math import sqrt, sin\r\nprint(sqrt(4))\r\n'.encode();path.write_bytes(raw)
        editor=self.window.open_path(path);editor.go_to(1,1);dialog=self.review();self.choose(dialog,'unused-import')
        dialog.apply();self.until(lambda:dialog.applied)
        self.assertEqual(path.read_bytes(),raw);self.assertTrue(editor.model.dirty)
        self.window.save_editor(editor);self.assertNotIn(b'sin',path.read_bytes());self.assertNotIn(b'\n',path.read_bytes().replace(b'\r\n',b''))
    def test_external_file_change_rejects_apply_and_preserves_both_versions(self):
        path=self.root/'main.py';path.write_text('import os\n',encoding='utf-8')
        editor=self.window.open_path(path);dialog=self.review();self.choose(dialog,'unused-import')
        path.write_text('external = 42\n',encoding='utf-8');dialog.apply();self.until(lambda:not dialog.pending)
        self.assertFalse(dialog.applied);self.assertEqual(editor.toPlainText(),'import os\n')
        self.assertEqual(path.read_text(encoding='utf-8'),'external = 42\n');self.assertIn('изменился',dialog.notice.text())
    def test_changing_selected_proposal_during_verification_requires_new_approval(self):
        path=self.root/'main.py';path.write_text('print(sqrt(4))\n',encoding='utf-8')
        editor=self.window.open_path(path);dialog=self.review();self.assertGreaterEqual(len(dialog.actions),2)
        first=dialog.items.currentRow();dialog.apply();dialog.items.setCurrentRow(1 if first==0 else 0)
        self.until(lambda:not dialog.pending);self.assertFalse(dialog.applied)
        self.assertEqual(editor.toPlainText(),'print(sqrt(4))\n');self.assertIn('другая правка',dialog.notice.text())
    def test_stale_revision_or_closed_document_cannot_apply(self):
        editor=self.editor('import os\n');dialog=self.review();editor.insertPlainText('# newer\n');before=editor.toPlainText()
        dialog.apply();self.assertEqual(editor.toPlainText(),before);self.assertFalse(dialog.apply_button.isEnabled())
        dialog.reject();editor.model.saved_text=editor.toPlainText();dialog=self.review()
        self.window.close_tab(self.window.tabs.indexOf(editor));dialog.apply();self.assertFalse(dialog.applied)
    def test_import_ambiguity_requires_selection_and_explicit_apply(self):
        editor=self.editor('print(sqrt(4))\n');dialog=self.review()
        values=[value for value in dialog.actions if value['kind']=='add-import'];self.assertEqual(len(values),2)
        self.assertEqual(editor.toPlainText(),'print(sqrt(4))\n')
        row=next(i for i,value in enumerate(dialog.actions) if 'from math import' in value['title']);dialog.items.setCurrentRow(row);dialog.apply()
        self.assertEqual(editor.toPlainText(),'from math import sqrt\nprint(sqrt(4))\n')
    def test_tab_change_permanently_invalidates_review_even_after_return(self):
        editor=self.editor('import os\n');other=self.editor('other=1\n')
        self.window.tabs.setCurrentWidget(editor);dialog=self.review();self.choose(dialog,'unused-import')
        self.window.tabs.setCurrentWidget(other);self.assertTrue(dialog.invalidated)
        self.window.tabs.setCurrentWidget(editor);dialog.preview();dialog.apply()
        self.assertFalse(dialog.apply_button.isEnabled());self.assertFalse(dialog.applied)
        self.assertEqual(editor.toPlainText(),'import os\n')
    def test_dynamic_source_explains_refusal_and_never_executes(self):
        sentinel=self.root/'executed';source=f'import os\nexec("open({str(sentinel)!r}, \'w\').write(\'bad\')")\n'
        editor=self.editor(source);dialog=self.review();self.assertFalse(dialog.actions)
        self.assertIn('динамич',dialog.notice.text());self.assertFalse(sentinel.exists());self.assertEqual(editor.toPlainText(),source)
    def test_missing_indent_has_compiled_local_preview_and_one_undo(self):
        source='if True:\nprint(1)\n';editor=self.editor(source,2)
        dialog=self.review();self.choose(dialog,'indentation');dialog.apply()
        self.assertEqual(editor.toPlainText(),'if True:\n    print(1)\n');editor.undo();self.assertEqual(editor.toPlainText(),source)
    def test_local_rename_updates_closure_not_shadowed_scope_or_literal(self):
        source='def f():\n    старое=1\n    def inner():\n        return старое\n    print("старое 🐍")\n    return старое\n'
        editor=self.editor(source,2,6);dialog=self.review();self.assertTrue(dialog.rename_button.isEnabled())
        with patch('expertidle.qtui.code_actions.QInputDialog.getText',return_value=('значение',True)):dialog.rename()
        self.until(lambda:not dialog.pending);self.choose(dialog,'rename');dialog.apply()
        self.assertIn('return значение',editor.toPlainText());self.assertIn('print("старое 🐍")',editor.toPlainText())
        editor.undo();self.assertEqual(editor.toPlainText(),source)
    def test_rename_collision_can_be_retried(self):
        editor=self.editor('def f():\n    old=1\n    value=2\n    return old, value\n',2,5);dialog=self.review()
        with patch('expertidle.qtui.code_actions.QInputDialog.getText',return_value=('value',True)):dialog.rename()
        self.until(lambda:not dialog.pending);self.assertTrue(dialog.rename_button.isEnabled());self.assertIn('определено',dialog.notice.text())
        with patch('expertidle.qtui.code_actions.QInputDialog.getText',return_value=('fresh',True)):dialog.rename()
        self.until(lambda:not dialog.pending);self.choose(dialog,'rename');dialog.apply();self.assertIn('fresh=1',editor.toPlainText())
    def test_occurrences_navigate_scope_without_editing(self):
        source='def a():\n    old=1\n    return old\ndef b():\n    old=2\n    return old\n'
        editor=self.editor(source,2,5);dialog=self.review(usages=True);self.assertEqual(len(dialog.actions),2)
        dialog.items.setCurrentRow(1);dialog.apply();self.assertEqual(editor.line_column()[0],3);self.assertEqual(editor.toPlainText(),source)
    def test_control_dot_menu_works_without_empty_selection_execution(self):
        editor=self.editor('value=1\n');editor.setFocus();QTest.qWait(20);captured=[]
        def inspect():
            menu=QApplication.activePopupWidget();captured.extend((a.text(),a.isEnabled()) for a in menu.actions());menu.close()
        QTimer.singleShot(0,inspect);QTest.keyClick(editor,Qt.Key.Key_Period,Qt.KeyboardModifier.ControlModifier)
        self.assertIn(('Выполнить выделение',False),captured);self.assertIsNone(self.window.kernel.process)
    def test_standard_context_menu_preserves_copy_paste_and_selection(self):
        editor=self.editor('print(1)');editor.selectAll();before=editor.textCursor().selectedText();captured=[]
        def inspect():
            menu=QApplication.activePopupWidget();captured.extend(a.text() for a in menu.actions());menu.close()
        QTimer.singleShot(0,inspect);self.window.code_actions().show_menu(standard=True,point=editor.mapToGlobal(editor.rect().center()))
        self.assertTrue(any('Copy' in text or 'Копировать' in text for text in captured))
        self.assertTrue(any('Paste' in text or 'Вставить' in text for text in captured));self.assertEqual(editor.textCursor().selectedText(),before)
    def test_stale_completion_error_does_not_open_popup_at_new_cursor(self):
        editor=self.editor('fo\nother=1');editor.go_to(1,2);old=editor.textCursor().position();revision=editor.revision
        editor.go_to(2,2);self.window.receive_analysis({'action':'complete','editor':editor.model.identity,'revision':revision,'cursor':old,'error':'old failed'})
        self.assertFalse(editor.completion.isVisible());self.assertNotEqual(self.window._last_error,'old failed')

    def show_bar(self,editor):
        editor.selectAll();controller=self.window.code_actions()
        self.until(lambda:controller.bar is not None and controller.bar.isVisible(),seconds=3)
        return controller
    def test_selection_bar_delayed_no_focus_steal_and_no_execution(self):
        editor=self.editor('print(1)');editor.setFocus();controller=self.show_bar(editor)
        self.assertIs(QApplication.focusWidget(),editor);self.assertEqual(editor.textCursor().selectedText(),'print(1)')
        self.assertEqual(controller.manager.stats()['active'],0);self.assertIsNone(self.window.kernel.process)
        self.assertFalse(controller.selection_timer.isActive());self.assertTrue(controller.bar_buttons['run'].isEnabled())
    def test_bar_comment_one_undo_preserves_source_and_does_not_run(self):
        editor=self.editor('print(1)\nprint(2)');before=editor.toPlainText();controller=self.show_bar(editor)
        QTest.mouseClick(controller.bar_buttons['comment'],Qt.MouseButton.LeftButton)
        self.assertEqual(editor.toPlainText(),'# print(1)\n# print(2)');editor.undo();self.assertEqual(editor.toPlainText(),before)
        self.assertIsNone(self.window.kernel.process)
    def test_escape_and_outside_click_close_bar_without_consuming_input(self):
        editor=self.editor('value=1');controller=self.show_bar(editor)
        selection=editor.textCursor().selectedText();QTest.keyClick(editor,Qt.Key.Key_Escape)
        self.assertFalse(controller.bar.isVisible());self.assertEqual(editor.textCursor().selectedText(),selection)
        controller.selection_changed(editor);self.until(lambda:controller.bar.isVisible())
        QTest.mouseClick(self.window.console.input,Qt.MouseButton.LeftButton)
        self.assertFalse(controller.bar.isVisible());self.assertFalse(controller.filter_active)
    def test_switch_welcome_or_completion_never_leaves_old_bar(self):
        editor=self.editor('first=1');controller=self.show_bar(editor)
        other=self.editor('second=2');self.assertFalse(controller.bar.isVisible())
        self.window.tabs.setCurrentWidget(editor);editor.selectAll();controller.selection_changed(editor);self.until(lambda:controller.bar.isVisible())
        editor.completion.show_items([{'name':'first','type':'statement','suffix':''}]);self.assertFalse(controller.bar.isVisible())
        editor.completion.hide();self.window.show_welcome();self.assertFalse(controller.bar.isVisible());self.assertFalse(controller.filter_active)
    def test_read_only_bar_does_not_offer_edits_and_fits_screen(self):
        editor=self.editor('value=1');editor.setReadOnly(True);controller=self.show_bar(editor)
        for name in ('comment','indent','outdent','fix'):self.assertFalse(controller.bar_buttons[name].isEnabled())
        from PySide6.QtCore import QRect,QPoint
        screen=editor.screen().availableGeometry();self.assertTrue(screen.contains(QRect(controller.bar.mapToGlobal(QPoint(0,0)),controller.bar.size())))
    def test_double_trigger_bar_run_executes_once_and_never_before_click(self):
        editor=self.editor('print(1)');controller=self.show_bar(editor);received=[]
        with patch.object(self.window,'run_selection',side_effect=lambda:received.append(editor.textCursor().selectedText())):
            self.assertEqual(received,[]);controller.bar_action('run');controller.bar_action('run')
        self.assertEqual(received,['print(1)'])
    def test_bar_clamps_to_moved_window_client_and_has_no_native_window(self):
        from PySide6.QtCore import QRect,QPoint
        self.window.move(220,120);editor=self.editor('value=1');controller=self.show_bar(editor)
        self.assertFalse(controller.bar.isWindow())
        inside=QRect(self.window.mapToGlobal(QPoint(0,0)),self.window.size())
        bounds=QRect(controller.bar.mapToGlobal(QPoint(0,0)),controller.bar.size())
        self.assertTrue(inside.contains(bounds));self.assertTrue(editor.screen().availableGeometry().contains(bounds))


if __name__=='__main__':unittest.main()
