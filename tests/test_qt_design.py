"""Live Qt regression checks for the redesigned controls and lifecycle."""
import os
from pathlib import Path
import tempfile
import unittest
import sys
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QFontInfo,QTextCursor
from PySide6.QtWidgets import QApplication,QTabBar
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style,Switch,Motion,app_icon
from expertidle.qtui.panes import Palette
from expertidle.qtui.window import Window
from expertidle.storage import Settings
from expertidle.documents import Document

class QtDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name);self.oldhook=sys.excepthook;self.errors=[]
        sys.excepthook=lambda kind,error,tb:self.errors.append(f'{kind.__name__}: {error}')
        self.window=Window(Settings(self.path),restore=False);self.window.show();QTest.qWait(100)
    def tearDown(self):
        try:
            self.window.shutdown();self.window.hide();self.window.deleteLater();QTest.qWait(80);self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.oldhook;self.temp.cleanup()
    def test_monospace_not_overridden(self):
        e=self.window.editor();self.assertTrue(e.font().fixedPitch());self.assertEqual(e.fontMetrics().horizontalAdvance('iiii'),e.fontMetrics().horizontalAdvance('WWWW'))
    def test_logo_is_real_vector_icon(self):
        icon=app_icon();self.assertFalse(icon.isNull());self.assertEqual(icon.pixmap(128,128).size().width(),128)
    def test_activity_bar_visible(self):self.assertTrue(self.window.activity_toolbar.isVisible());self.assertEqual(set(self.window.activity_buttons),{'project','search','variables','debug','git','terminal'})
    def test_primary_run_is_filled(self):self.assertTrue(self.window.run_button.primary)
    def test_custom_vector_close_button_closes_correct_moved_tab(self):
        a=self.window.add_document(Document(text=''));b=self.window.add_document(Document(text=''))
        self.window.tabs.tabBar().moveTab(self.window.tabs.indexOf(a),0)
        close=self.window.tabs.tabBar().tabButton(0,QTabBar.ButtonPosition.RightSide);QTest.mouseClick(close,Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.tabs.indexOf(a),-1);self.assertGreaterEqual(self.window.tabs.indexOf(b),0)
    def test_examples_outside_release(self):self.assertTrue(self.window.project.is_relative_to(self.path))
    def test_palette_filter_keys_and_cleanup(self):
        hits=[];p=Palette(self.window,self.window.motion,'Палитра команд',[('Сохранить','Ctrl+S save',lambda:hits.append(1)),('Настройки','Ctrl+, settings',lambda:None)])
        p.show();QTest.qWait(250);p.search.setText('сохр');self.assertEqual(p.items.count(),1);self.assertIsNotNone(p._dimmer)
        p.activate();QTest.qWait(80);self.assertEqual(hits,[1]);self.assertIsNone(p._dimmer);p.deleteLater()
    def test_palette_empty_result_is_not_executable(self):
        p=Palette(self.window,self.window.motion,'Палитра команд',[]);p.show();QTest.qWait(30);p.activate();self.assertTrue(p.isVisible());p.close();p.deleteLater()
    def test_focus_effect_ends(self):
        self.window.motion.set_reduced(False);border=self.window.focus_borders[0];border.activate(True)
        # Wait for the final Qt tick, not a wall-clock guess under test load.
        import time
        stop=time.monotonic()+2.
        while any(k[0]==id(border) for k in self.window.motion.active) and time.monotonic()<stop:QTest.qWait(10)
        self.assertAlmostEqual(border.amount,1.);self.assertAlmostEqual(border.travel,1.);self.assertFalse(any(k[0]==id(border) for k in self.window.motion.active))
    def test_switch_keyboard_and_reduced_motion(self):
        s=Switch('Движение',Motion(True),self.window);s.show();s.setFocus();QTest.keyClick(s,Qt.Key.Key_Space);self.assertTrue(s.isChecked());self.assertEqual(s.position,1.)
    def test_update_actions_present(self):
        names=[title for title,_,__ in self.window.commands];self.assertIn('Установить обновление…',names);self.assertIn('Вернуться к предыдущей версии…',names)
    def test_diagnostic_survives_highlighter(self):
        e=self.window.add_document(Document(text='x = missing\n'));revision=e.revision
        e.set_analysis({'revision':revision,'items':[{'line':1,'column':4,'end_column':11,'severity':'warning','message':'Unknown'}],'spans':[(1,4,1,11,'keyword')]})
        QTest.qWait(80);self.assertEqual(e.revision,revision);self.assertEqual(len(e.diagnostics),1)
    def test_no_stale_editor_timer_after_closed_tab(self):
        e=self.window.add_document(Document(text=''));self.window.close_tab(self.window.tabs.indexOf(e));QTest.qWait(700);self.assertEqual(self.errors,[])

    def test_compact_breadcrumb_does_not_overlap_backup_status(self):
        self.window.resize(1000,700);self.window.breadcrumb.setText('Очень длинное имя проекта / '*12+'main.py');QTest.qWait(120)
        a=self.window.breadcrumb.geometry();b=self.window.recovery_label.geometry();self.assertLess(a.right(),b.left())
        self.assertGreater(self.window.editor().viewport().width(),220)
    def test_minimap_collapses_in_narrow_editor(self):
        self.window.resize(1000,700);QTest.qWait(80);self.assertTrue(self.window.editor().minimap.isHidden())
        self.window.resize(1650,980);QTest.qWait(80);self.assertFalse(self.window.editor().minimap.isHidden())

if __name__=='__main__':unittest.main()
