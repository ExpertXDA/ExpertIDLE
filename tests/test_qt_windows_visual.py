"""Real Qt surface/settings checks; native DWM itself is a separate platform gate."""
from __future__ import annotations
import os,sys,tempfile,unittest
from pathlib import Path
from PySide6.QtCore import Qt,QEvent,QCoreApplication
from PySide6.QtGui import QImage,QPainter,QColor
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.qtui.design import apply_style,Motion
from expertidle.qtui.window import Window
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.qtui.native_backdrop import NativeBackdrop,paint_native_tint
from expertidle.qtui.materials import paint_scene
from expertidle.native_windows import BackdropBackend
from tests.test_windows_visual import FakeAPI

class NativeVisualQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.errors=[];self.oldhook=sys.excepthook;sys.excepthook=lambda k,e,t:self.errors.append(str(e))
        self.w=Window(Settings(Path(self.temp.name)),restore=False);self.w.show();QTest.qWait(60);self.extra=[]
    def tearDown(self):
        for widget in self.extra:
            if isValid(widget):widget.close();widget.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater();QTest.qWait(30)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        sys.excepthook=self.oldhook;self.temp.cleanup();self.assertEqual(self.errors,[])
    def prefs(self):
        p=PreferencesDialog(self.w,self.w.data);self.extra.append(p);p.show();QTest.qWait(40);return p
    def test_material_options(self):self.assertEqual([self.prefs().backdrop.itemData(i) for i in range(5)],['auto','acrylic','mica','off','transparent'])
    def test_cancel_keeps_material(self):
        p=self.prefs();before=dict(self.w.data);p.backdrop.setCurrentIndex(2);p.reject();self.assertEqual(self.w.data,before)
    def test_apply_saves_material(self):
        p=self.prefs();p.backdrop.setCurrentIndex(2);self.w.apply_preferences(p.values());QTest.qWait(20);self.assertEqual(Settings(self.w.settings.directory).data['windows_backdrop'],'mica')
    def test_nonwindows_no_fake_native_success(self):
        if os.name=='nt' and QApplication.platformName()=='windows':self.skipTest('Native result is checked by native suite')
        self.assertFalse(self.w._native_backdrop.result.applied);self.assertEqual(self.w._native_backdrop.result.reason,'not_native_windows')
    def test_ordinary_opacity_remains_one(self):self.assertEqual(self.w.windowOpacity(),1.)
    def test_branded_main_chrome_replaces_windows_caption(self):
        self.assertEqual(bool(self.w.windowFlags() & Qt.WindowType.FramelessWindowHint),os.name=='nt')
        self.assertEqual(self.w.main_chrome is not None,os.name=='nt')
        if self.w.main_chrome is not None:
            self.assertIn('ExpertIDLE',self.w.main_chrome.title.text());self.assertTrue(self.w.main_chrome.close_button.isVisible())
    def test_no_idle_backdrop_timer(self):QTest.qWait(200);self.assertFalse(self.w._native_backdrop.timer.isActive())
    def test_configure_coalesces(self):
        for _ in range(20):self.w._native_backdrop.configure(self.w.data)
        QTest.qWait(20);self.assertFalse(self.w._native_backdrop.timer.isActive())
    def test_native_tint_has_real_alpha(self):
        im=QImage(120,80,QImage.Format.Format_ARGB32_Premultiplied);im.fill(Qt.GlobalColor.transparent);p=QPainter(im);paint_native_tint(p,im.rect());p.end();self.assertGreater(im.pixelColor(60,40).alpha(),0);self.assertLess(im.pixelColor(60,40).alpha(),90)
    def test_windows_workspace_prepares_argb_before_paint(self):
        c=self.w._native_backdrop;c.native=True;c.prepared=False;c.backend=BackdropBackend(FakeAPI());c.prepare_surface()
        self.assertTrue(c.prepared);self.assertTrue(self.w.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground))
        self.assertTrue(self.w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground));c.native=False
    def test_tint_does_not_accumulate_across_repaints(self):
        im=QImage(120,80,QImage.Format.Format_ARGB32_Premultiplied);im.fill(Qt.GlobalColor.transparent);p=QPainter(im);paint_native_tint(p,im.rect());p.end();first=im.copy();p=QPainter(im);paint_native_tint(p,im.rect());p.end();self.assertEqual(im,first)
    def test_fallback_is_fully_opaque(self):
        im=QImage(120,80,QImage.Format.Format_ARGB32_Premultiplied);im.fill(Qt.GlobalColor.transparent);m=Motion();m.configure({});p=QPainter(im);paint_scene(p,im.rect(),m);p.end();self.assertEqual(im.pixelColor(50,40).alpha(),255)
    def test_material_controls_do_not_run_python(self):
        p=self.prefs();p.backdrop.setCurrentIndex(1);p.glass_density.setValue(70);self.assertIsNone(self.w.kernel.process)
    def test_reduced_motion_does_not_erase_material_choice(self):
        self.w.apply_preferences({'windows_backdrop':'mica','reduced_motion':True});self.assertEqual(self.w.data['windows_backdrop'],'mica')
    def test_native_message_policy_result_is_serializable(self):
        import json
        self.assertEqual(json.loads(json.dumps(self.w._native_backdrop.result.to_dict()))['native_visual_verified'],False)
    def test_dispose_cancels_scheduled_apply(self):
        c=self.w._native_backdrop;c.schedule();c.dispose();self.assertFalse(c.timer.isActive());self.assertTrue(c.closed)
    def test_settings_page_supports_keyboard(self):
        p=self.prefs();p.backdrop.setFocus();QTest.keyClick(p.backdrop,Qt.Key.Key_End);self.assertEqual(p.backdrop.currentData(),'transparent')

    def test_docks_have_visual_controllers(self):
        self.assertTrue(all(hasattr(dock,'_native_backdrop') for dock in self.w.docks.values()))
    def test_floating_material_keeps_window_opacity(self):
        dock=self.w.docks['variables'];dock.setFloating(True);dock.show();QTest.qWait(80)
        self.assertEqual(dock.windowOpacity(),1.0)
        dock.setFloating(False);QTest.qWait(30)
    def test_docked_dwm_contract_does_not_call_winid(self):
        dock=self.w.docks['variables'];controller=dock._native_backdrop
        controller.native=True;controller.backend=BackdropBackend(FakeAPI())
        old=dock.winId;dock.winId=lambda:(_ for _ in ()).throw(AssertionError('child hwnd'))
        try:
            controller.apply();self.assertEqual(controller.result.reason,'docked_widget')
        finally:controller.native=False;dock.winId=old
    def test_new_material_handles_released_on_shutdown(self):
        controllers=[d._native_backdrop for d in self.w.docks.values()]
        self.w.shutdown();self.assertTrue(all(c.closed for c in controllers))

if __name__=='__main__':unittest.main()
