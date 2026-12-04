"""qt.9 actual Qt input, vector overlays, data integrity and lifecycle."""
import sys,time,tempfile,unittest
from pathlib import Path
from PySide6.QtCore import Qt,QEvent,QCoreApplication,QPoint
from PySide6.QtWidgets import QApplication,QLineEdit,QDialog,QVBoxLayout,QListWidget,QPushButton,QTreeView
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.qtui.interactions import ActionHalo,ViewAccent,feedback

class InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.errors=[];self.old=sys.excepthook;sys.excepthook=lambda k,e,t:self.errors.append(str(e))
        self.w=Window(Settings(Path(self.tmp.name)),restore=False);self.w.motion.quality='full';self.w.motion.economy=False;self.extras=[]
        self.w.show();QTest.qWait(360)
    def tearDown(self):
        for x in self.extras:
            if isValid(x):x.close();x.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater();QTest.qWait(50)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        sys.excepthook=self.old;self.tmp.cleanup();self.assertEqual(self.errors,[])
    def view(self):return self.w.action_motion.items[id(self.w.file_tree)]
    def test_project_has_live_view_accent(self):self.assertIsInstance(self.view(),ViewAccent)
    def test_input_halo_is_input_transparent(self):
        halo=self.w.action_motion.items[id(self.w.variable_filter)];self.assertTrue(halo.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents));self.assertEqual(halo.focusPolicy(),Qt.FocusPolicy.NoFocus)
    def test_selection_applies_immediately_while_accent_moves(self):
        v=self.w.file_tree;a=self.w.file_model.index(str(self.w.project/'hello.py'));b=self.w.file_model.index(str(self.w.project/'welcome.py'))
        v.setCurrentIndex(a);QTest.qWait(230);before=self.view().selection;v.setCurrentIndex(b)
        self.assertEqual(v.currentIndex(),b);self.assertNotEqual(before,self.view().row_rect(b));QTest.qWait(30)
        self.assertNotEqual(self.view().selection,self.view().row_rect(b));QTest.qWait(230);self.assertEqual(self.view().selection,self.view().row_rect(b))
    def test_overlays_do_not_rasterize_docks(self):
        for dock in self.w.docks.values():self.assertIsNone(dock.graphicsEffect())
    def test_typing_is_not_delayed_by_focus_animation(self):
        field=self.w.variable_filter;field.setFocus();QTest.keyClicks(field,'hello');self.assertEqual(field.text(),'hello');QTest.qWait(40)
        halo=self.w.action_motion.items[id(field)];self.assertGreater(halo.focusLevel,0.)
    def test_multiple_focus_changes_settle(self):
        f=self.w.variable_filter;f.setFocus();QTest.qWait(20);self.w.console.input.setFocus()
        deadline=time.monotonic()+1.5
        while time.monotonic()<deadline and (id(self.w.action_motion.items[id(f)]),b'focusLevel') in self.w.motion.active:QTest.qWait(10)
        self.assertEqual(self.w.action_motion.items[id(f)].focusLevel,0.)
    def test_button_action_is_not_delayed(self):
        p=QPushButton('Action',self.w);p.setGeometry(20,100,100,40);p.show();self.extras.append(p);self.w.action_motion.scan();hits=[];p.clicked.connect(lambda:hits.append(1))
        QTest.mouseClick(p,Qt.MouseButton.LeftButton);self.assertEqual(hits,[1]);self.assertGreater(self.w.action_motion.items[id(p)].pulse,0.)
    def test_clicks_not_duplicated(self):
        p=QPushButton('Action',self.w);p.show();self.extras.append(p);self.w.action_motion.scan();hits=[];p.clicked.connect(lambda:hits.append(1))
        for _ in range(4):QTest.mouseClick(p,Qt.MouseButton.LeftButton)
        self.assertEqual(len(hits),4)
    def test_no_continuous_ripple(self):
        b=self.w.run_button;h=self.w.action_motion.items[id(b)];h.trigger();QTest.qWait(480)
        self.assertEqual(h.pulse,0.);self.assertNotIn((id(h),b'pulse'),self.w.motion.active)
    def test_settings_have_local_motion(self):
        d=PreferencesDialog(self.w,self.w.data,'motion');self.extras.append(d);d.show();QTest.qWait(80)
        h=self.w.action_motion.items[id(d.quality)];self.assertIs(h.motion,d.motion)
    def test_cancel_interaction_setting_keeps_root(self):
        d=PreferencesDialog(self.w,self.w.data,'motion');self.extras.append(d);d.checks['interaction_animations'].setChecked(False);d.reject()
        self.assertTrue(self.w.data['interaction_animations']);self.assertTrue(self.w.motion.enabled('interaction_animations'))
    def test_apply_interaction_setting_persists(self):
        self.w.apply_preferences({'interaction_animations':False});self.assertFalse(Settings(self.w.settings.directory).data['interaction_animations'])
    def test_reduced_motion_disables_decoration_and_tree_animation(self):
        self.w.apply_preferences({'reduced_motion':True});self.assertFalse(self.w.file_tree.isAnimated());self.w.variable_filter.setFocus();QTest.qWait(30)
        h=self.w.action_motion.items[id(self.w.variable_filter)];self.assertEqual(h.focusLevel,0.)
    def test_toggle_disables_decor_not_selection(self):
        self.w.apply_preferences({'interaction_animations':False});v=self.w.file_tree;idx=self.w.file_model.index(str(self.w.project/'hello.py'));v.setCurrentIndex(idx)
        self.assertEqual(v.currentIndex(),idx);self.assertEqual(self.view().amount,0.)
    def test_model_reset_clears_accent(self):
        v=QListWidget(self.w);v.addItems(['a','b']);v.show();self.extras.append(v);self.w.action_motion.scan();v.setCurrentRow(1);QTest.qWait(30);v.clear()
        a=self.w.action_motion.items[id(v)];self.assertEqual(a.amount,0.)
    def test_change_pulses_are_coalesced(self):
        v=QListWidget(self.w);v.addItems(['a']);v.resize(200,140);v.show();self.extras.append(v);self.w.action_motion.scan();a=self.w.action_motion.items[id(v)]
        v.item(0).setText('b');QTest.qWait(30);first=self.w.motion.active.get((id(a),b'change'));v.item(0).setText('c')
        self.assertIs(first,self.w.motion.active.get((id(a),b'change')))
    def test_hiding_view_cancels_transitions(self):
        v=self.w.file_tree;v.setCurrentIndex(self.w.file_model.index(str(self.w.project/'hello.py')));v.hide();QTest.qWait(15)
        self.assertEqual(self.view().amount,0.);self.assertFalse([k for k in self.w.motion.active if k[0]==id(self.view())])
    def test_navigation_changes_cursor_immediately(self):
        e=self.w.editor();e.go_to(8);self.assertEqual(e.textCursor().blockNumber(),7);self.assertTrue(e.action_accent.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
    def test_save_feedback_does_not_modify_document(self):
        e=self.w.editor();old=e.toPlainText();self.assertTrue(self.w.save_editor(e));self.assertEqual(e.toPlainText(),old);self.assertEqual(e.action_accent.kind,'save')
    def test_save_feedback_reaches_end(self):
        e=self.w.editor();feedback(e,'save');QTest.qWait(650);self.assertEqual(e.action_accent.progress,0.)
    def test_scrollbar_keeps_real_value(self):
        e=self.w.editor();bar=e.verticalScrollBar();bar.setValue(min(5,bar.maximum()));self.assertEqual(bar.value(),min(5,bar.maximum()));QTest.qWait(40);bar.grab()
    def test_native_fields_in_dialog_are_discovered(self):
        d=QDialog(self.w);box=QVBoxLayout(d);f=QLineEdit();box.addWidget(f);self.extras.append(d);d.show();QTest.qWait(50);self.assertIn(id(f),self.w.action_motion.items)
    def test_rescanning_does_not_duplicate_controllers(self):
        self.w.action_motion.scan();before=len(self.w.action_motion.items);self.w.action_motion.scan();self.assertEqual(before,len(self.w.action_motion.items))
    def test_deleted_control_removes_controller(self):
        f=QLineEdit(self.w);f.show();self.w.action_motion.scan();key=id(f);self.assertIn(key,self.w.action_motion.items)
        f.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.assertNotIn(key,self.w.action_motion.items)
    def test_float_redock_keeps_one_tree(self):
        d=self.w.docks['project'];content=d.widget()
        for _ in range(3):d.setFloating(True);QTest.qWait(15);d.setFloating(False);QTest.qWait(15)
        self.assertIs(d.widget(),content);self.assertIsNone(d.graphicsEffect());self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
    def test_ordinary_typing_does_not_start_navigation_glow(self):
        e=self.w.editor();e.setFocus();QTest.keyClicks(e,'# test');self.assertFalse(hasattr(e,'action_accent'))
    def test_disabled_button_stops_action_before_visual_transition(self):
        b=self.w.run_button;hits=[];b.clicked.connect(lambda:hits.append(1));b.setEnabled(False)
        QTest.mouseClick(b,Qt.MouseButton.LeftButton);self.assertEqual(hits,[])
        deadline=time.monotonic()+1.5
        while time.monotonic()<deadline and (id(b),b'availability') in self.w.motion.active:QTest.qWait(10)
        self.assertAlmostEqual(b.availability,.33,places=12)
    def test_enabled_button_restores_opacity(self):
        b=self.w.run_button;b.setEnabled(False);QTest.qWait(40);b.setEnabled(True)
        deadline=time.monotonic()+1.5
        while time.monotonic()<deadline and (id(b),b'availability') in self.w.motion.active:QTest.qWait(10)
        self.assertEqual(b.availability,1.)
    def test_foreign_model_index_ignored(self):
        view=QListWidget(self.w);view.addItem('foreign');self.extras.append(view)
        self.assertTrue(self.view().row_rect(view.model().index(0,0)).isEmpty())
    def test_dispose_removes_event_filter_and_controllers(self):
        m=self.w.action_motion;m.dispose();self.assertEqual(m.items,{});self.assertFalse(m.timer.isActive())

if __name__=='__main__':unittest.main()
