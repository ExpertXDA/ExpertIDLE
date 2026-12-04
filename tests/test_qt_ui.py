"""Actual Qt GUI checks. They require PySide6 and a graphical/offscreen Qt backend.
These checks have NOT been run in the authoring environment when Qt is missing.
"""
from pathlib import Path
import json
import tempfile
import time
import unittest
import sys

from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style,Button,Motion,C
from expertidle.qtui.window import Window
from expertidle.storage import Settings
from expertidle.documents import Document


class QtGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.errors=[];self.old_hook=sys.excepthook
        sys.excepthook=lambda kind,error,trace:self.errors.append(f'{kind.__name__}: {error}')
        self.window=Window(Settings(self.root/'config'),restore=False,start_kernel=False);self.window.resize(1500,960);self.window.show();self.pump(180)
    def tearDown(self):
        try:
            self.window.shutdown();self.window.hide();self.window.deleteLater();self.pump(80);self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.old_hook;self.temp.cleanup()
    def pump(self,ms=60):QTest.qWait(ms);self.app.processEvents()
    def editor(self,text=''):
        e=self.window.add_document(Document(text=text));self.pump();return e
    def test_01_window_and_palette(self):
        self.assertTrue(self.window.isVisible());self.assertEqual(C['cyan'],'#79DFFF');self.assertEqual(C['pink'],'#FF99C8');self.assertEqual(len(self.window.docks),7)
    def test_02_button_click_release_outside(self):
        b=Button('Test',motion=Motion(True),parent=self.window);b.resize(120,40);b.show();hits=[];b.clicked.connect(lambda:hits.append(1));self.pump()
        QTest.mousePress(b,Qt.MouseButton.LeftButton,pos=QPoint(20,20));QTest.mouseRelease(b,Qt.MouseButton.LeftButton,pos=QPoint(150,60));self.assertEqual(hits,[])
        QTest.mouseClick(b,Qt.MouseButton.LeftButton,pos=QPoint(20,20));self.assertEqual(hits,[1])
    def test_03_keyboard_button_activation(self):
        b=Button('Test',motion=Motion(True),parent=self.window);b.show();b.setFocus();hits=[];b.clicked.connect(lambda:hits.append(1));QTest.keyClick(b,Qt.Key.Key_Space);self.assertEqual(hits,[1])
    def test_04_document_edit_marks_dirty(self):
        e=self.editor();QTest.keyClicks(e,'hello');self.assertTrue(e.model.dirty);self.assertIn('hello',e.model.text)
    def test_05_autoindent(self):
        e=self.editor('if True:');e.moveCursor(QTextCursor.MoveOperation.End);QTest.keyClick(e,Qt.Key.Key_Return);self.assertEqual(e.toPlainText(),'if True:\n    ')
    def test_06_duplicate_undo(self):
        e=self.editor('x=1');e.duplicate();self.assertEqual(e.toPlainText(),'x=1\nx=1');e.undo();self.assertEqual(e.toPlainText(),'x=1')
    def test_07_move_line(self):
        e=self.editor('one\ntwo\nthree');e.go_to(2);e.move_lines(True);self.assertEqual(e.toPlainText(),'two\none\nthree')
    def test_08_tab_move_preserves_document(self):
        e=self.editor('unique');i=self.window.tabs.indexOf(e);self.window.tabs.tabBar().moveTab(i,0);self.assertIs(self.window.tabs.widget(0),e)
    def test_09_snapshot_contains_unsaved(self):
        e=self.editor('unsaved 🐍');self.window.snapshot();self.window.snapshots.flush();data=self.window.recovery.load();self.assertIn('unsaved 🐍',[d['text'] for d in data['documents']])
    def test_10_stale_analysis_ignored(self):
        e=self.editor('x=1');e.set_analysis({'revision':-1,'items':[{'line':1,'severity':'error'}]});self.assertEqual(e.diagnostics,[])
    def test_11_diagnostics_and_navigation(self):
        e=self.editor('x=\n');response={'revision':e.revision,'items':[{'line':1,'column':1,'end_column':2,'message':'test','severity':'error'}],'spans':[]};e.set_analysis(response);self.window.update_problems();self.assertEqual(self.window.problems.topLevelItemCount(),1)
    def test_12_dock_float_restore(self):
        dock=self.window.docks['variables'];state=self.window.saveState(3);dock.setFloating(True);self.pump();self.assertTrue(dock.isFloating());self.window.restoreState(state,3);self.assertFalse(dock.isFloating())
    def test_13_reduced_motion_no_animation(self):
        self.window.motion.set_reduced(True);self.window.motion.animate(self.window.run_button,b'hover',1.);self.assertEqual(self.window.run_button.hover,1.);self.assertFalse(self.window.motion.active)
    def test_14_animation_changes_real_property(self):
        self.window.motion.set_reduced(False);b=self.window.run_button;b.setHover(0.);self.window.motion.animate(b,b'hover',1.,150);self.pump(60);self.assertGreater(b.hover,0.);self.pump(160);self.assertAlmostEqual(b.hover,1.,places=2)
    def test_15_minimap_is_in_viewport_margin(self):
        e=self.editor('x=1\n'*50);self.assertTrue(e.minimap.isVisible());self.assertGreaterEqual(e.viewportMargins().right(),80)
    def test_16_breakpoint_tracks_inserted_line(self):
        e=self.editor('a=1\nb=2');e.breakpoints={2:{'condition':''}};e.anchor_breakpoints();e.moveCursor(QTextCursor.MoveOperation.Start);e.insertPlainText('# new\n');self.assertIn(3,e.breakpoints)
    def test_17_console_python_and_variables(self):
        self.window.execute_command({'op':'exec','source':'answer=6*7; print(answer)'});deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            self.pump(30)
            if self.window.variables.topLevelItemCount():break
        self.assertIn('42',self.window.console.output.toPlainText());self.assertGreater(self.window.variables.topLevelItemCount(),0)
    def test_18_completions_popup(self):
        e=self.editor('a.ap');e.moveCursor(QTextCursor.MoveOperation.End);e.completion.show_items([{'name':'append','suffix':'pend','type':'function'}]);self.pump();self.assertTrue(e.completion.isVisible());e.completion.activate(e.completion.item(0));self.assertEqual(e.toPlainText(),'a.append')
    def test_19_find_replace_all_undo(self):
        e=self.editor('hello hello');self.window.find_text.setText('hello');self.window.replace_text.setText('world');self.window.replace_all();self.assertEqual(e.toPlainText(),'world world');e.undo();self.assertEqual(e.toPlainText(),'hello hello')
    def test_20_vector_render_has_physical_pixels(self):
        pix=self.window.run_button.grab();self.assertFalse(pix.isNull());self.assertGreaterEqual(pix.width(),self.window.run_button.width())
    def test_21_compact_top_toolbar(self):
        self.window.resize(1000,700);self.pump();self.assertTrue(self.window.run_button.isVisible());self.assertLessEqual(self.window.stop_button.mapTo(self.window,QPoint(0,0)).x()+self.window.stop_button.width(),self.window.width())
    def test_22_focus_layout(self):
        self.window.apply_layout('focus');self.pump();self.assertTrue(all(not d.isVisible() for d in self.window.docks.values()))

if __name__=='__main__':unittest.main()
