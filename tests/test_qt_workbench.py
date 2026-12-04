from __future__ import annotations
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from expertidle.storage import Settings
from expertidle.documents import Document
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.qtui.feedback import MotionMenu
from expertidle.qtui.review import FormatPreview,HistoryDialog


class WorkbenchUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.w=Window(Settings(Path(self.temp.name)/'profile'),restore=False)
        self.w.show();QTest.qWait(20);self.dialogs=[]
    def tearDown(self):
        for d in self.dialogs:d.close();d.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater();QTest.qWait(20);self.temp.cleanup()
    def editor(self,text='foo foo\nbar foo'):
        e=self.w.add_document(Document(text=text));e.analysis_timer.stop();return e
    def find(self,text='foo',replace=False):
        self.w.show_find(replace);b=self.w.find_bar;b.query.setText(text);b.refresh();return b
    def wait(self,predicate,seconds=5):
        stop=time.monotonic()+seconds
        while time.monotonic()<stop:
            QTest.qWait(20)
            if predicate():return
        self.fail('Condition not met')
    def test_search_toggle_captions_fit_native_metrics(self):
        self.editor();b=self.find()
        for button in (b.case,b.word,b.regex):
            self.assertGreaterEqual(button.width()-21,button.fontMetrics().horizontalAdvance(button.text()))
    def test_find_highlights_count(self):
        e=self.editor();b=self.find();self.assertEqual(len(e._search_ranges),3);self.assertIn('3',b.count.text())
    def test_find_next_wrap(self):
        e=self.editor('foo foo');b=self.find();b.navigate();self.assertEqual(e.textCursor().selectionStart(),0)
        b.navigate();self.assertEqual(e.textCursor().selectionStart(),4);b.navigate();self.assertEqual(e.textCursor().selectionStart(),0)
    def test_enter_before_debounce_uses_new_query(self):
        e=self.editor('foo bar');b=self.find('foo');b.query.setText('bar');b.navigate()
        self.assertEqual(e.textCursor().selectedText(),'bar')
    def test_single_replace_before_debounce_never_uses_old_matches(self):
        e=self.editor('foo bar');b=self.find('foo',True);b.navigate();b.query.setText('bar');b.replacement.setText('NEW');b.replace_current()
        self.assertEqual(e.toPlainText(),'foo bar');self.assertEqual(e.textCursor().selectedText(),'bar')
        b.replace_current();self.assertEqual(e.toPlainText(),'foo NEW')
    def test_case_enter_before_debounce(self):
        e=self.editor('Foo foo');b=self.find('foo');b.case.setChecked(True);b.navigate()
        self.assertEqual(e.textCursor().selectionStart(),4)
    def test_status_only_message_has_no_toast(self):
        self.w.message('Готово • 0.000 с',notify=False)
        self.assertEqual(len(self.w.notifications.cards),0)
        self.assertIn('Готово',self.w.statusBar().currentMessage())
    def test_crafted_project_open_does_not_submit_git(self):
        project=Path(self.temp.name)/'crafted';project.mkdir();(project/'.git').write_text('gitdir: \\\\attacker\\share\\repo\n')
        with patch.object(self.w.git,'submit') as submit:self.w.set_project(project,save=False);self.w.refresh_git_gutter();submit.assert_not_called()
        self.assertFalse(self.w._git_trusted);self.assertIn('разрешение',self.w.branch_label.text())
    def test_git_confirmation_controls_status_and_gutter(self):
        project=Path(self.temp.name)/'trusted';project.mkdir();path=project/'main.py';path.write_text('value = 1\n');self.w.set_project(project,save=False);editor=self.w.open_path(path);self.w.gutter_timer.stop()
        with patch.object(self.w.git,'submit',return_value=7) as submit:
            with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel):self.assertIsNone(self.w.git_refresh())
            submit.assert_not_called()
            with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):self.assertEqual(self.w.git_refresh(),7)
            submit.assert_called_once_with('status',project,scope=str(project),git_generation=self.w._git_generation);submit.reset_mock()
            self.w.refresh_git_gutter();self.assertEqual(submit.call_args.args[:2],('gutter',project));self.assertEqual(submit.call_args.kwargs['path'],str(path));self.assertEqual(submit.call_args.kwargs['identity'],editor.model.identity)
    def test_find_previous_wrap(self):
        e=self.editor('foo foo');b=self.find();b.navigate(True);self.assertEqual(e.textCursor().selectionStart(),4)
    def test_case_toggle(self):
        self.editor('Foo foo');b=self.find();b.case.setChecked(True);b.refresh();self.assertEqual(len(b.matches),1)
    def test_whole_word(self):
        self.editor('foo foobar');b=self.find();b.word.setChecked(True);b.refresh();self.assertEqual(len(b.matches),1)
    def test_regex_real_worker(self):
        self.editor('a1 b22');b=self.find(r'\d+');b.regex.setChecked(True);b.refresh();self.wait(lambda:b.pending is None)
        self.assertEqual(b.matches,[[1,2],[4,6]])
    def test_regex_error_visible(self):
        self.editor();b=self.find('[');b.regex.setChecked(True);b.refresh();self.wait(lambda:b.pending is None)
        self.assertTrue(b.info.isVisible());self.assertEqual(b.matches,[])
    def test_unicode_highlight_positions(self):
        e=self.editor('🐟foo 🐟foo');b=self.find();self.assertEqual(e._search_ranges,[(2,5),(8,11)])
    def test_replace_single_undo(self):
        e=self.editor('foo foo');b=self.find(replace=True);b.replacement.setText('new');b.navigate();b.replace_current()
        self.assertEqual(e.toPlainText(),'new foo');e.undo();self.assertEqual(e.toPlainText(),'foo foo')
    def test_replace_all_undo_preserves_disk(self):
        p=Path(self.temp.name)/'a.py';p.write_text('foo foo');e=self.w.open_path(p);b=self.find(replace=True);b.replacement.setText('bar');b.replace_all()
        self.assertEqual(e.toPlainText(),'bar bar');self.assertEqual(p.read_text(),'foo foo');e.undo();self.assertEqual(e.toPlainText(),'foo foo')
    def test_regex_replace_group(self):
        e=self.editor('x=1 y=2');b=self.find(r'(\w)=(\d)',True);b.regex.setChecked(True);b.replacement.setText(r'\1: \2');b.replace_all()
        self.wait(lambda:e.toPlainText()=='x: 1 y: 2');e.undo();self.assertEqual(e.toPlainText(),'x=1 y=2')
    def test_stale_replace_rejected(self):
        e=self.editor();b=self.find();source=e.toPlainText();revision=e.revision;b.pending=77;e.insertPlainText('new')
        b.receive({'id':77,'action':'replace','editor':e.model.identity,'revision':revision,'source':source,'needle':'foo','text':'BAD','matches':[]})
        self.assertNotEqual(e.toPlainText(),'BAD')
    def test_readonly_replace_blocked(self):
        e=self.editor();e.setReadOnly(True);b=self.find();b.replacement.setText('bad');b.replace_all();self.assertEqual(e.toPlainText(),'foo foo\nbar foo')
    def test_escape_removes_highlights(self):
        e=self.editor();b=self.find();QTest.keyClick(b.query,Qt.Key.Key_Escape);self.wait(lambda:not b.isVisible());self.assertEqual(e._search_ranges,[])
    def test_tab_switch_clears_old_highlights(self):
        e=self.editor();b=self.find();other=self.editor('bar');self.assertEqual(e._search_ranges,[]);self.assertEqual(other._search_ranges,[])
    def test_open_close_reopen_race(self):
        self.editor();b=self.find();b.dismiss();b.open();QTest.qWait(350);self.assertTrue(b.isVisible());self.assertGreater(b.height(),20)
    def test_reduced_motion_finishes_search_reveal(self):
        self.editor();b=self.find();self.w.motion.set_reduced(True);QTest.qWait(10);self.assertGreater(b.height(),20)
    def test_search_compact_controls(self):
        self.w.resize(1000,700);self.editor();b=self.find(replace=True);QTest.qWait(250)
        self.assertGreater(b.query.width(),40);self.assertLessEqual(b.all.geometry().right(),b.replace_row.width())
    def test_notifications_dont_steal_focus(self):
        e=self.editor();e.setFocus();before=QApplication.focusWidget();self.w.message('Сохранено');QTest.qWait(50);self.assertIs(QApplication.focusWidget(),before)
    def test_duplicate_notifications_coalesced(self):
        self.w.message('Одинаково');self.w.message('Одинаково');self.assertEqual(len(self.w.notifications.cards),1)
    def test_notifications_bounded(self):
        for i in range(8):self.w.message(str(i))
        self.assertEqual(len(self.w.notifications.cards),3)
    def test_error_notification_persists(self):
        self.w.error('Ошибка');card=self.w.notifications.cards[-1];self.assertFalse(card.timer.isActive());self.assertIn('Ошибка',self.w.console.output.toPlainText())
    def test_notification_hover_pauses_timer(self):
        self.w.message('Hello');card=self.w.notifications.cards[-1];QTest.mouseMove(card,card.rect().center());QTest.qWait(20);self.assertFalse(card.timer.isActive())
    def test_notification_reduced_motion_close(self):
        self.w.message('Saved');card=self.w.notifications.cards[-1];card.dismiss();self.w.motion.set_reduced(True);QTest.qWait(20);self.assertNotIn(card,self.w.notifications.cards)
    def test_menu_keyboard_action(self):
        menu=MotionMenu('Test',self.w);self.dialogs.append(menu);calls=[];action=menu.addAction('Сохранить');action.triggered.connect(lambda:calls.append(1))
        menu.popup(self.w.mapToGlobal(QPoint(100,80)));QTest.qWait(30);menu.setActiveAction(action);QTest.keyClick(menu,Qt.Key.Key_Return)
        self.assertEqual(calls,[1]);self.assertFalse(menu.isVisible())
    def test_menu_accent_moves(self):
        menu=MotionMenu('Test',self.w);self.dialogs.append(menu);a=menu.addAction('First');b=menu.addAction('Second')
        menu.popup(self.w.mapToGlobal(QPoint(100,80)));menu.highlight(a);QTest.qWait(160);old=menu.rail.y();menu.highlight(b);QTest.qWait(160);self.assertGreater(menu.rail.y(),old)
    def test_menu_escape_cleans_animation(self):
        menu=MotionMenu('Test',self.w);self.dialogs.append(menu);menu.addAction('First');menu.popup(self.w.mapToGlobal(QPoint(100,80)));QTest.keyClick(menu,Qt.Key.Key_Escape)
        self.assertFalse(any(key[0]==id(menu) for key in self.w.motion.active))
    def preview(self,e,after='x = 1\n'):
        d=FormatPreview(self.w,e,{'tool':'ruff','text':after});self.dialogs.append(d);d.show();return d
    def test_format_preview_cancel_no_changes(self):
        e=self.editor('x=1');d=self.preview(e);d.reject();self.assertEqual(e.toPlainText(),'x=1')
    def test_format_apply_one_undo(self):
        e=self.editor('x=1');d=self.preview(e);d.apply();self.assertEqual(e.toPlainText(),'x = 1\n');e.undo();self.assertEqual(e.toPlainText(),'x=1')
    def test_format_preview_stale_blocked(self):
        e=self.editor('x=1');d=self.preview(e);e.insertPlainText('#changed\n');original=e.toPlainText();d.apply();self.assertEqual(e.toPlainText(),original);self.assertFalse(d.apply_button.isEnabled())
    def test_format_preview_readonly(self):
        e=self.editor('x=1');d=self.preview(e);e.setReadOnly(True);d.apply();self.assertEqual(e.toPlainText(),'x=1')
    def test_format_duplicate_apply_does_not_mutate_again(self):
        e=self.editor('x=1');d=self.preview(e);d.apply();revision=e.revision;d.apply();self.assertEqual(e.revision,revision)
    def test_history_stale_scope_ignored(self):
        d=HistoryDialog(self.w);self.dialogs.append(d);d.requests.add(12)
        d.receive({'id':12,'action':'history','scope':'different','items':[]});self.assertEqual(d.items,[]);self.assertIn(12,d.requests)
    def test_history_close_ignores_late_response(self):
        d=HistoryDialog(self.w);self.dialogs.append(d);d.requests.add(12);d.reject()
        d.receive({'id':12,'action':'history','scope':d.scope,'items':[{'oid':'a'*40,'author':'A','date':'2026','subject':'S'}]});self.assertEqual(d.items,[])
    def test_history_filter_unicode(self):
        d=HistoryDialog(self.w);self.dialogs.append(d);d.items=[{'oid':'a'*40,'author':'Жора','date':'2026','subject':'Тест'}];d.render();d.filter.setText('жора');self.assertFalse(d.list.item(0).isHidden());d.filter.setText('none');self.assertTrue(d.list.item(0).isHidden())
