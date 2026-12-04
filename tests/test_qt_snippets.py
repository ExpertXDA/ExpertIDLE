"""Real Editor snippet sessions, UTF-16 offsets, mirrors and single Undo."""
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import Qt,QCoreApplication,QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from expertidle.documents import Document
from expertidle.qtui.design import Motion,apply_style
from expertidle.qtui.editor import Editor
from expertidle.snippets import builtins
from tests.test_snippets import user_snippet


class SnippetGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.editor=Editor(Document(),{'indent_width':4},Motion(reduced=True));self.editor.resize(800,600);self.editor.show()
        self.catalog={item['id']:item for item in builtins()}
    def tearDown(self):
        self.editor.end_snippet();self.editor.analysis_timer.stop();self.editor.completion.hide()
        self.editor.hide();self.editor.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    def insert(self,identity):self.assertTrue(self.editor.insert_snippet(self.catalog[identity]))
    def selection(self):return self.editor.textCursor().selectedText().replace('\u2029','\n')
    def test_insertion_is_one_undo_and_redo_has_no_stale_fields(self):
        self.editor.setPlainText('# before\n');self.editor.moveCursor(QTextCursor.MoveOperation.End)
        before=self.editor.toPlainText();self.insert('for')
        self.assertEqual(self.selection(),'item');self.editor.undo()
        self.assertEqual(self.editor.toPlainText(),before);self.assertIsNone(self.editor.snippet_session)
        self.editor.redo();self.assertIn('for item in items:',self.editor.toPlainText());self.assertIsNone(self.editor.snippet_session)
    def test_every_builtin_navigates_all_fields_in_an_indented_scope(self):
        for value in builtins():
            with self.subTest(snippet=value['id']):
                self.editor.end_snippet();self.editor.setPlainText('def host():\n    ');self.editor.moveCursor(QTextCursor.MoveOperation.End)
                self.assertTrue(self.editor.insert_snippet(value))
                defaults={field['id']:field['default'] for field in value['placeholders'] if field['id']}
                for identity in sorted(defaults):
                    self.assertEqual(self.selection(),defaults[identity])
                    QTest.keyClick(self.editor,Qt.Key.Key_Tab)
                self.assertIsNone(self.editor.snippet_session)
    def test_tab_shift_tab_escape_and_normal_indent(self):
        self.insert('def');self.assertEqual(self.selection(),'function')
        QTest.keyClick(self.editor,Qt.Key.Key_Tab);self.assertEqual(self.selection(),'args')
        QTest.keyClick(self.editor,Qt.Key.Key_Backtab);self.assertEqual(self.selection(),'function')
        QTest.keyClick(self.editor,Qt.Key.Key_Escape);self.assertIsNone(self.editor.snippet_session)
        self.editor.moveCursor(QTextCursor.MoveOperation.End);QTest.keyClick(self.editor,Qt.Key.Key_Tab)
        self.assertTrue(self.editor.toPlainText().endswith('pass    '))
    def test_typing_updates_mirrors_and_one_undo_restores_both(self):
        self.insert('main');QTest.keyClicks(self.editor,'launch');QTest.qWait(15)
        self.assertIn('def launch():',self.editor.toPlainText());self.assertTrue(self.editor.toPlainText().endswith('launch()'))
        self.editor.undo();self.assertIn('def main():',self.editor.toPlainText());self.assertTrue(self.editor.toPlainText().endswith('main()'))
    def test_tab_flushes_mirror_before_timer_fires_and_final_tab_ends(self):
        self.insert('list-comprehension');self.editor.insertPlainText('entry')
        QTest.keyClick(self.editor,Qt.Key.Key_Tab)
        self.assertEqual(self.editor.toPlainText(),'[entry for entry in items]');self.assertEqual(self.selection(),'items')
        QTest.keyClick(self.editor,Qt.Key.Key_Tab);self.assertIsNone(self.editor.snippet_session)
        self.assertEqual(self.editor.textCursor().position(),len(self.editor.toPlainText()))
    def test_unicode_before_inside_and_after_mirrored_fields(self):
        self.editor.setPlainText('строка = "🐍"\n');self.editor.moveCursor(QTextCursor.MoveOperation.End)
        item=user_snippet(body='${1} + ${1} + "🐍"',defaults=((1,'имя 🐍'),))
        self.assertTrue(self.editor.insert_snippet(item));self.assertEqual(self.selection(),'имя 🐍')
        self.editor.insertPlainText('новое 🐈');QTest.qWait(15)
        self.assertTrue(self.editor.toPlainText().endswith('новое 🐈 + новое 🐈 + "🐍"'))
        self.assertEqual(self.editor.snippet_session.fields[0][2]-self.editor.snippet_session.fields[0][1],8)
    def test_selection_is_not_replaced_without_explicit_wrap(self):
        self.editor.setPlainText('print(1)\nprint(2)');self.editor.selectAll();before=self.editor.toPlainText()
        self.assertFalse(self.editor.insert_snippet(self.catalog['if']));self.assertEqual(self.editor.toPlainText(),before)
        self.assertTrue(self.editor.insert_snippet(self.catalog['if'],wrap=True))
        self.assertEqual(self.editor.toPlainText(),'if condition:\n    print(1)\n    print(2)')
        self.editor.undo();self.assertEqual(self.editor.toPlainText(),before)
    def test_wrap_inside_two_space_scope_preserves_nested_indent(self):
        self.editor.settings['indent_width']=2
        self.editor.setPlainText('def outer():\n  print(1)\n  if True:\n    print(2)')
        cursor=QTextCursor(self.editor.document().findBlockByNumber(1));cursor.setPosition(self.editor.document().characterCount()-1,QTextCursor.MoveMode.KeepAnchor);self.editor.setTextCursor(cursor)
        self.assertTrue(self.editor.insert_snippet(self.catalog['if'],wrap=True))
        self.assertEqual(self.editor.toPlainText(),'def outer():\n  if condition:\n    print(1)\n    if True:\n      print(2)')
    def test_wrap_refuses_incomplete_code_and_multiline_string_without_changes(self):
        for text in ('message = """first\n    literal spaces\n"""','message = f"""first\n    {value}\n"""','if broken:', '# comment only'):
            self.editor.setPlainText(text);self.editor.selectAll()
            self.assertFalse(self.editor.insert_snippet(self.catalog['if'],wrap=True))
            self.assertEqual(self.editor.toPlainText(),text)
    def test_wrap_preserves_a_literal_tab_inside_single_line_string(self):
        self.editor.setPlainText('message = "a\tb"');self.editor.selectAll()
        self.assertTrue(self.editor.insert_snippet(self.catalog['if'],wrap=True))
        self.assertEqual(self.editor.toPlainText(),'if condition:\n    message = "a\tb"')
    def test_edit_outside_session_and_set_plain_text_end_without_stale_mirror(self):
        self.insert('main');self.editor.insertPlainText('launch')
        cursor=QTextCursor(self.editor.document());cursor.setPosition(self.editor.document().characterCount()-1);cursor.insertText('\n# outside')
        QTest.qWait(15);self.assertIsNone(self.editor.snippet_session);self.assertTrue(self.editor.toPlainText().endswith('# outside'))
        self.editor.setPlainText('');self.insert('for');self.editor.setPlainText('replacement');QTest.qWait(15)
        self.assertIsNone(self.editor.snippet_session);self.assertEqual(self.editor.toPlainText(),'replacement')
    def test_crlf_policy_and_disk_remain_intact_until_save(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'пример.py';path.write_bytes(b'# example\r\n')
            self.editor.model=Document.load(path);self.editor.setPlainText(self.editor.model.text);self.editor.moveCursor(QTextCursor.MoveOperation.End)
            self.insert('for');self.assertEqual(path.read_bytes(),b'# example\r\n')
            self.editor.model.save();self.assertIn(b'\r\nfor item',path.read_bytes())
            self.assertNotIn(b'\n',path.read_bytes().replace(b'\r\n',b''))

    def test_read_only_cancels_pending_session_without_editing(self):
        self.insert('main');self.editor.insertPlainText('launch');before=self.editor.toPlainText()
        self.editor.setReadOnly(True);QTest.qWait(15)
        self.assertIsNone(self.editor.snippet_session);self.assertEqual(self.editor.toPlainText(),before)
        QTest.keyClick(self.editor,Qt.Key.Key_Tab);self.assertEqual(self.editor.toPlainText(),before)


class WindowSnippetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        import sys
        from expertidle.storage import Settings
        from expertidle.qtui.window import Window
        self.tmp=tempfile.TemporaryDirectory(prefix='ExpertIDLE snippets ');self.root=Path(self.tmp.name)
        self.settings=Settings(self.root/'profile');self.settings.data.update(reduced_motion=True,interpreter=sys.executable)
        import traceback
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda typ,exc,tb:self.errors.append(''.join(traceback.format_exception(typ,exc,tb)))
        self.window=Window(self.settings,restore=False);self.window.show();self.window.window_transition.settle()
        self.dialogs=[]
    def tearDown(self):
        import sys
        for dialog in self.dialogs:dialog.hide();dialog.deleteLater()
        self.window.shutdown();self.window.hide();self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(25)
        sys.excepthook=self.old_hook;self.tmp.cleanup();self.assertEqual(self.errors,[])
    def editor(self,text=''):
        editor=self.window.add_document(Document(text=text));editor.moveCursor(QTextCursor.MoveOperation.End);editor.analysis_timer.stop();return editor
    def library(self):
        self.window.show_snippets();QTest.qWait(25);return self.window.snippet_dialog
    def until(self,predicate,seconds=6):
        import time
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:QTest.qWait(15)
        self.assertTrue(predicate(),self.errors)
    def test_store_and_library_are_lazy_and_completion_prefix_has_one_undo(self):
        self.assertIsNone(self.window._snippet_store);self.assertIsNone(self.window.snippet_dialog)
        editor=self.editor('🐍 = 1\n    fo');items=self.window.snippet_completions(editor)
        entry=next(item for item in items if item['name']=='for')
        editor.completion.show_items([entry]);QTest.keyClick(editor.completion,Qt.Key.Key_Tab)
        self.assertEqual(editor.toPlainText(),'🐍 = 1\n    for item in items:\n        pass')
        self.assertEqual(editor.textCursor().selectedText(),'item')
        editor.undo();self.assertEqual(editor.toPlainText(),'🐍 = 1\n    fo')
        self.assertIsNone(self.window.kernel.process)
    def test_library_cancel_and_insertion_do_not_execute_or_write_source(self):
        editor=self.editor('');before=editor.toPlainText();dialog=self.library()
        dialog.search.setText('main');self.assertIn('def main()',dialog.preview_text.toPlainText())
        self.assertTrue(dialog.insert_button.isEnabled());dialog.reject()
        self.assertEqual(editor.toPlainText(),before);self.assertIsNone(self.window.kernel.process)
        dialog=self.library();dialog.search.setText('main');QTest.mouseClick(dialog.insert_button,Qt.MouseButton.LeftButton)
        self.assertIn('def main()',editor.toPlainText());self.assertTrue(editor.model.dirty)
        self.assertIsNone(self.window.kernel.process)
    def test_library_rejects_stale_revision_and_selected_text_is_preserved(self):
        editor=self.editor('keep me');dialog=self.library();editor.insertPlainText(' changed');before=editor.toPlainText()
        dialog.insert();self.assertEqual(editor.toPlainText(),before);self.assertFalse(dialog.insert_button.isEnabled())
        dialog.reject();editor.selectAll();dialog=self.library()
        self.assertFalse(dialog.insert_button.isEnabled());self.assertEqual(editor.textCursor().selectedText(),before)
    def test_jedi_results_and_snippets_remain_separate_and_stale_snippet_is_rejected(self):
        editor=self.editor('fo');position=editor.textCursor().position()
        self.window.receive_analysis({'action':'complete','editor':editor.model.identity,'revision':editor.revision,
            'cursor':position,'items':[{'name':'format','suffix':'rmat','type':'function'}]})
        data=[editor.completion.item(i).data(Qt.ItemDataRole.UserRole) for i in range(editor.completion.count())]
        self.assertTrue(any(item['type']=='snippet' for item in data));self.assertTrue(any(item['type']=='function' for item in data))
        entry=next(item for item in data if item['type']=='snippet');editor.insertPlainText('x');before=editor.toPlainText()
        editor.insert_completion(entry);self.assertEqual(editor.toPlainText(),before)
    def test_unknown_python_disables_completion_and_explicit_probe_updates_library(self):
        editor=self.editor('fo');self.window._snippet_versions.clear()
        entry=next(item for item in self.window.snippet_completions(editor) if item['name']=='for')
        self.assertFalse(entry['enabled']);editor.completion.show_items([entry]);editor.completion.activate(editor.completion.item(0))
        self.assertEqual(editor.toPlainText(),'fo');editor.completion.hide()
        dialog=self.library();self.until(lambda:self.window.snippet_python_version() is not None)
        self.assertFalse(dialog.timer.isActive());self.assertEqual(dialog.manager.stats()['active'],0)
        self.assertTrue(dialog.insert_button.isEnabled());self.assertIsNone(self.window.kernel.process)
    def test_custom_version_requirement_is_respected(self):
        self.editor();item=user_snippet();item['min_python']=[3,15];self.window.snippet_store().upsert(item)
        dialog=self.library();dialog.search.setText('user-example')
        self.assertFalse(dialog.insert_button.isEnabled());self.assertIn('3.15',dialog.state.text())
    def test_failed_version_refresh_does_not_keep_a_stale_success(self):
        self.editor();self.window.interpreter=str(self.root/'missing-python.exe')
        self.window._snippet_versions[self.window.snippet_python_key()]=(3,15)
        dialog=self.library();self.assertTrue(dialog.insert_button.isEnabled())
        dialog.probe_version();self.until(lambda:dialog.probe_id is None)
        self.assertIsNone(self.window.snippet_python_version());self.assertFalse(dialog.insert_button.isEnabled())
        self.assertIn('Не удалось',dialog.notice.text())
    def test_edit_user_data_copy_import_export_and_builtin_immutability(self):
        import json
        from unittest.mock import patch
        from expertidle.qtui.snippets_dialog import EditSnippet
        self.editor();dialog=self.library();self.assertFalse(dialog.controls['edit'].isEnabled())
        self.assertFalse(dialog.controls['delete'].isEnabled());before=builtins()
        store=self.window.snippet_store();item=user_snippet(body='print(${1})',defaults=((1,'"Привет 🐍"'),))
        edit=EditSnippet(self.window,store,item);self.dialogs.append(edit);edit.save()
        self.assertEqual(store.users,[item]);self.assertEqual(before,builtins())
        target=self.root/'bundle.json'
        with patch('expertidle.qtui.snippets_dialog.QFileDialog.getSaveFileName',return_value=(str(target),'')):dialog.export_file()
        self.assertEqual(json.loads(target.read_text(encoding='utf-8'))['snippets'],[item])
        store.delete(item['id'])
        with patch('expertidle.qtui.snippets_dialog.QFileDialog.getOpenFileName',return_value=(str(target),'')):dialog.import_file()
        self.assertEqual(store.users,[item]);self.assertIsNone(self.window.kernel.process)
        dialog.search.setText('user-example');self.assertTrue(dialog.controls['edit'].isEnabled())
    def test_copy_builtin_through_real_dialog_keeps_original_and_saves_user_copy(self):
        from PySide6.QtCore import QTimer
        self.editor();dialog=self.library();dialog.search.setText('main')
        original=next(item for item in builtins() if item['id']=='main')
        QTimer.singleShot(0,lambda:dialog.child.save())
        QTest.mouseClick(dialog.controls['copy'],Qt.MouseButton.LeftButton)
        users=self.window.snippet_store().users;self.assertEqual(len(users),1)
        self.assertEqual(users[0]['source'],'user');self.assertTrue(users[0]['id'].startswith('user-main-'))
        self.assertEqual(users[0]['body'],original['body']);self.assertEqual(next(i for i in builtins() if i['id']=='main'),original)
    def test_save_flushes_mirrors_but_keeps_placeholder_navigation(self):
        path=self.root/'main.py';path.write_text('',encoding='utf-8');editor=self.window.open_path(path)
        editor.insert_snippet(next(item for item in builtins() if item['id']=='main'));editor.insertPlainText('launch')
        self.assertTrue(self.window.save_editor(editor))
        self.assertTrue(path.read_text(encoding='utf-8').endswith('launch()'));self.assertIsNotNone(editor.snippet_session)
        QTest.keyClick(editor,Qt.Key.Key_Tab);self.assertEqual(editor.textCursor().selectedText(),'pass')
    def test_field_table_edits_multiline_defaults_without_json_and_validates_numbers(self):
        from expertidle.qtui.snippets_dialog import EditSnippet
        store=self.window.snippet_store();dialog=EditSnippet(self.window,store,user_snippet())
        self.dialogs.append(dialog);dialog.fields.setCurrentCell(0,0)
        dialog.default_editor.setPlainText('print("Привет 🐍")\nprint(2)')
        dialog.save();self.assertEqual(store.users[0]['placeholders'][0]['default'],'print("Привет 🐍")\nprint(2)')
        other=EditSnippet(self.window,store,user_snippet(identity='user-other'));self.dialogs.append(other)
        other.fields.item(0,0).setText('not an ID');other.save()
        self.assertIn('Номер поля',other.notice.text());self.assertEqual(len(store.users),1)
    def test_palette_snippet_mode_loads_only_when_selected_and_inserts_by_search(self):
        from expertidle.qtui.panes import Palette
        editor=self.editor();self.assertIsNone(self.window._snippet_store)
        palette=Palette(self.window,self.window.motion,'Команды',[],modes={'Команды':[],'Шаблоны':self.window.snippet_choices})
        self.dialogs.append(palette);palette.show();self.assertIsNone(self.window._snippet_store)
        palette.set_mode('Шаблоны');palette.search.setText('main');self.assertIsNotNone(self.window._snippet_store)
        self.assertEqual(palette.items.count(),1);palette.activate();QTest.qWait(25)
        self.assertIn('def main():',editor.toPlainText());self.assertIsNone(self.window.kernel.process)
    def test_repeated_command_palette_does_not_retain_closed_dialogs(self):
        from expertidle.qtui.panes import Palette
        from PySide6.QtCore import QTimer
        for _ in range(4):
            QTimer.singleShot(0,lambda:QApplication.activeModalWidget().reject())
            self.window.command_palette()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.assertEqual(self.window.findChildren(Palette),[])
        self.assertIsNone(self.window._snippet_store)
    def test_deleted_view_cancels_overlay_and_disconnects_external_model(self):
        from PySide6.QtWidgets import QListView
        from PySide6.QtGui import QStandardItemModel,QStandardItem
        from shiboken6 import isValid
        view=QListView(self.window);model=QStandardItemModel(self.window);model.appendRow(QStandardItem('one'))
        view.setModel(model);view.show();self.window.action_motion.scan()
        controller=self.window.action_motion.items[id(view)];identity=id(view)
        view.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.assertTrue(controller._disposed);self.assertFalse(isValid(view));self.assertNotIn(identity,self.window.action_motion.items)
        model.appendRow(QStandardItem('after delete'));QTest.qWait(20)
    def test_switching_tabs_clears_session_and_shell_draft_is_unchanged(self):
        editor=self.editor();self.window.console.input.setPlainText('for i in range(3):')
        editor.insert_snippet(next(item for item in builtins() if item['id']=='for'))
        other=self.editor('other = 1');self.assertIsNone(editor.snippet_session)
        self.assertEqual(self.window.console.input.toPlainText(),'for i in range(3):')
        self.assertIsNone(self.window.kernel.process)


if __name__=='__main__':unittest.main()
