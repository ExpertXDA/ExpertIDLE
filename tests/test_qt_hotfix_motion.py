"""qt.8 regression: dock compositing and live unfolding. Real Qt, no Computer Use.

Native topology policy uses a FakeAPI on Linux; this is NOT a DWM visual test.
"""
from __future__ import annotations
import tempfile,sys,unittest,time
from pathlib import Path
from PySide6.QtCore import Qt,QPoint,QRectF,QEvent,QCoreApplication
from PySide6.QtGui import QColor,QPainter,QImage
from PySide6.QtWidgets import QApplication,QWidget,QDialog,QLabel,QVBoxLayout,QGraphicsDropShadowEffect
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.qtui.design import apply_style,Motion
from expertidle.qtui.window import Window
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.qtui.panes import Palette
from expertidle.qtui.effects import floating_shadow,Reveal
from expertidle.qtui.surface_motion import SurfaceEffect,Dismissal,unfold_rect
from expertidle.native_windows import BackdropBackend
from tests.test_windows_visual import FakeAPI

class Marker(QWidget):
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor(13,246,86));p.end()

def marker_bounds(image):
    # Only Qt and the standard library are required by this regression suite.
    im=image.convertToFormat(QImage.Format.Format_RGBA8888)
    data=bytes(im.constBits());stride=im.bytesPerLine();left=im.width();top=im.height();right=bottom=-1
    for y in range(im.height()):
        row=y*stride
        for x in range(im.width()):
            i=row+x*4
            if data[i+1]>170 and data[i]<40 and 50<data[i+2]<115:
                left=min(left,x);right=max(right,x);top=min(top,y);bottom=max(bottom,y)
    return None if right<0 else (left,top,right,bottom)

class UnfoldGeometryTests(unittest.TestCase):
    def test_all_types_start_empty(self):
        for kind in ('dialog','page','menu','combo','tooltip'):
            self.assertTrue(unfold_rect(QRectF(46,104,220,300),0,kind).isEmpty())
    def test_all_types_finish_exact(self):
        r=QRectF(46,104,220,300)
        for kind in ('dialog','page','menu','combo','tooltip'):self.assertEqual(unfold_rect(r,1,kind),r)
    def test_growth_is_monotonic(self):
        r=QRectF(46,104,220,300)
        for kind in ('dialog','page','menu','combo','tooltip'):
            rects=[unfold_rect(r,p,kind) for p in (0,.1,.25,.5,.75,1)]
            self.assertEqual([x.height() for x in rects],sorted(x.height() for x in rects))
            self.assertTrue(all(r.contains(x) for x in rects[1:]))
    def test_dialog_grows_from_center(self):
        r=QRectF(46,104,220,300);self.assertEqual(unfold_rect(r,.2).center(),r.center())
    def test_menu_grows_from_top(self):
        r=QRectF(46,104,220,300);self.assertEqual(unfold_rect(r,.2,'menu').top(),r.top())
    def test_combo_above_anchor_grows_up(self):
        r=QRectF(46,104,220,300);self.assertEqual(unfold_rect(r,.2,'combo','bottom').bottom(),r.bottom())

class DockMotionRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.errors=[];self.extra=[];self.oldhook=sys.excepthook
        sys.excepthook=lambda kind,e,t:self.errors.append(str(e))
        self.w=Window(Settings(Path(self.temp.name)),restore=False);self.w.motion.quality='full';self.w.motion.economy=False
        self.w.show();QTest.qWait(330)
    def tearDown(self):
        for obj in self.extra:
            if isValid(obj):obj.close();obj.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater();QTest.qWait(40)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        sys.excepthook=self.oldhook;self.temp.cleanup();self.assertEqual(self.errors,[])
    def wait(self,predicate,ms=2000):
        deadline=time.monotonic()+ms/1000
        while time.monotonic()<deadline and not predicate():QTest.qWait(10)
        self.assertTrue(predicate())
    def dialog(self):
        p=QDialog(self.w);p.resize(300,180);box=QVBoxLayout(p);box.addWidget(QLabel('Чёткий текст'))
        self.extra.append(p);return p
    def test_docked_child_never_prepares_native_alpha(self):
        d=self.w.docks['project'];c=d._native_backdrop;c.native=True;c.backend=BackdropBackend(FakeAPI())
        try:
            c.prepare_surface();self.assertFalse(c.prepared)
            self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
            self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_NativeWindow))
        finally:c.native=False
    def test_redocking_clears_legacy_alpha_and_no_background(self):
        d=self.w.docks['project'];c=d._native_backdrop
        d.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True);c.prepared=True
        c.prepare_surface();self.assertFalse(c.prepared)
        self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground))
    def test_float_redock_topology_cleans_alpha(self):
        d=self.w.docks['project'];c=d._native_backdrop;c.native=True;c.backend=BackdropBackend(FakeAPI())
        try:
            d.setFloating(True);c.prepare_surface();self.assertTrue(c.prepared)
            d.setFloating(False);c.prepare_surface();self.assertFalse(c.prepared)
            self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        finally:c.native=False
    def test_floating_chrome_never_rasterizes_dock(self):
        d=self.w.docks['project'];d.setFloating(True);QTest.qWait(70)
        self.assertIsNone(d.graphicsEffect());self.assertGreater(d.elevation,0.)
        d.setFloating(False);self.wait(lambda:d.elevation==0.);self.assertIsNone(d.graphicsEffect());self.assertEqual(d.elevation,0.)
    def test_legacy_shadow_is_removed(self):
        d=self.w.docks['project'];d.setGraphicsEffect(QGraphicsDropShadowEffect(d))
        floating_shadow(d,True);self.assertIsNone(d.graphicsEffect())
    def test_repeated_redock_keeps_one_live_content_tree(self):
        d=self.w.docks['project'];content=d.widget()
        for _ in range(5):
            d.setFloating(True);QTest.qWait(12);d.setFloating(False);QTest.qWait(12)
        self.assertIs(d.widget(),content);self.assertIsNone(d.graphicsEffect())
        self.assertEqual(len([x for x in self.w.findChildren(type(d)) if x.objectName()=='dock_project']),1)
    def test_marker_is_not_copied_at_parent_offset(self):
        d=self.w.docks['project'];m=Marker(d);m.setGeometry(22,62,14,12);m.show();m.raise_()
        self.w.motion.set_reduced(True)
        for _ in range(3):
            d.setFloating(True);QTest.qWait(15);d.setFloating(False);QTest.qWait(15)
        self.w.apply_layout('studio');QTest.qWait(40);m.raise_()
        image=self.w.grab().toImage();ratio=self.w.devicePixelRatioF();pt=m.mapTo(self.w,QPoint())
        bounds=marker_bounds(image);self.assertIsNotNone(bounds)
        expected=(round(pt.x()*ratio),round(pt.y()*ratio),round((pt.x()+m.width())*ratio)-1,round((pt.y()+m.height())*ratio)-1)
        self.assertEqual(bounds,expected)
    def test_show_primes_before_first_frame(self):
        p=self.dialog();p.show();effect=p.graphicsEffect();self.assertIsInstance(effect,SurfaceEffect)
        self.assertEqual(effect.progress,0.);self.assertTrue(effect.isEnabled())
    def test_dialog_has_intermediate_unfold_geometry(self):
        p=self.dialog();p.show();effect=p.graphicsEffect();self.wait(lambda:0.<effect.progress<1.)
        p.grab();self.assertGreater(effect.progress,0.);self.assertLess(effect.progress,1.)
        self.assertGreater(effect.last_clip.height(),0.);self.assertLess(effect.last_clip.height(),effect.last_source.height())
    def test_open_close_before_queued_begin_does_not_resurrect(self):
        p=self.dialog();p.show();p.hide();QTest.qWait(50)
        self.assertFalse(p.isVisible());self.assertFalse(p.graphicsEffect().isEnabled())
    def test_show_hide_show_has_single_live_animation(self):
        p=self.dialog();p.show();p.hide();p.show();QTest.qWait(50)
        effect=p.graphicsEffect();self.assertIn((id(effect),b'progress'),self.w.motion.active)
        self.assertFalse([g for g in self.w.surface_transitions.ghosts if isValid(g) and not g.finished and g.owner==id(p)])
        self.wait(lambda:not effect.isEnabled())
    def test_reduced_motion_settles_open_surface(self):
        p=self.dialog();p.show();QTest.qWait(40);self.w.motion.set_reduced(True)
        self.assertEqual(p.graphicsEffect().progress,1.);self.assertFalse(p.graphicsEffect().isEnabled())
    def test_surface_toggle_opens_without_animation(self):
        self.w.motion.policy['surface_animations']=False;p=self.dialog();p.show();QTest.qWait(20)
        self.assertFalse(p.graphicsEffect().isEnabled());self.assertEqual(p.graphicsEffect().progress,1.)
    def test_close_action_and_focus_not_delayed(self):
        hits=[];p=Palette(self.w,self.w.motion,'Команды',[('Действие','',lambda:hits.append(1))]);self.extra.append(p)
        p.show();QTest.qWait(45);p.activate();QTest.qWait(15)
        self.assertEqual(hits,[1]);self.assertFalse(p.isVisible())
    def test_closed_surface_releases_all_ghosts(self):
        p=self.dialog();p.show();self.wait(lambda:not p.graphicsEffect().isEnabled());p.close()
        self.wait(lambda:not any(isValid(g) and not g.finished for g in self.w.surface_transitions.ghosts))
    def test_economy_keeps_dismissal_independent_from_opening(self):
        self.w.motion.economy=True
        self.w.motion.policy['surface_animations']=False
        p=self.dialog();p.show();QTest.qWait(20)
        p.reject()
        self.assertFalse(p.isVisible())
        ghosts=[g for g in self.w.surface_transitions.ghosts if isValid(g) and g.owner==id(p)]
        self.assertEqual(len(ghosts),1)
        self.w.motion.set_reduced(True)
        self.assertTrue(ghosts[0].finished)
        self.assertIsNone(ghosts[0].image)
    def test_curtain_never_captures_panel(self):
        d=self.w.docks['project'];before=d.graphicsEffect();cover=Reveal(d,self.w.motion,180)
        self.assertIs(d.graphicsEffect(),before);self.assertFalse(hasattr(cover,'image'))
        self.assertTrue(cover.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.wait(lambda:not isValid(cover) or cover.finished)
    def test_repeated_curtain_replaces_previous(self):
        d=self.w.docks['project'];a=Reveal(d,self.w.motion,180);b=Reveal(d,self.w.motion,180)
        self.assertTrue(a.finished);self.assertIs(d._opening_curtain,b)
    def test_hide_during_curtain_cleans_it(self):
        d=self.w.docks['project'];cover=Reveal(d,self.w.motion);d.hide()
        self.assertTrue(cover.finished);self.assertIsNone(d._opening_curtain)
    def test_preferences_toggle_persists(self):
        p=PreferencesDialog(self.w,self.w.data,'motion');self.extra.append(p)
        p.checks['surface_animations'].setChecked(False);self.w.apply_preferences(p.values())
        self.assertFalse(Settings(self.w.settings.directory).data['surface_animations'])
    def test_preferences_cancel_does_not_change_policy(self):
        p=PreferencesDialog(self.w,self.w.data,'motion');self.extra.append(p)
        p.checks['surface_animations'].setChecked(False);p.reject()
        self.assertTrue(self.w.motion.enabled('surface_animations'))
    def test_glass_preferences_preview_and_persistence(self):
        p=PreferencesDialog(self.w,self.w.data);self.extra.append(p)
        p.window_tint.setValue(88);p.dialog_blur.setValue(0)
        self.assertEqual(p.motion.window_tint,88)
        self.assertEqual(p.motion.dialog_blur,0)
        self.assertEqual(self.w.motion.window_tint,76)
        self.w.apply_preferences(p.values())
        saved=Settings(self.w.settings.directory).data
        self.assertEqual((saved['window_tint'],saved['dialog_blur']),(88,0))
    def test_preview_is_visual_only_and_respects_pending_off(self):
        p=PreferencesDialog(self.w,self.w.data,'motion');self.extra.append(p);p.show();QTest.qWait(330)
        p.checks['surface_animations'].setChecked(False);p.preview_surface();preview=p._surface_preview;self.extra.append(preview);QTest.qWait(20)
        self.assertFalse(preview.graphicsEffect().isEnabled());self.assertIsNone(self.w.kernel.process)
    def test_hide_root_invalidates_queued_open(self):
        p=self.dialog();p.show();self.w.hide();QTest.qWait(50)
        self.assertFalse(p.graphicsEffect().isEnabled())
    def test_preview_close_cancels_local_animation(self):
        p=PreferencesDialog(self.w,self.w.data,'motion');self.extra.append(p);p.show();QTest.qWait(340)
        p.preview_surface();preview=p._surface_preview;self.extra.append(preview)
        self.wait(lambda:(id(preview.graphicsEffect()),b'progress') in p.motion.active)
        effect=preview.graphicsEffect();preview.hide()
        self.assertNotIn((id(effect),b'progress'),p.motion.active)
    def test_effect_child_offset_is_applied_once(self):
        # A unique pixel marker exposes the exact +46,+104 double-offset class.
        parent=QWidget(self.w);parent.setGeometry(310,180,440,400);parent.show();parent.raise_()
        child=Marker(parent);child.setGeometry(46,104,200,220);child.show()
        effect=SurfaceEffect(child,self.w.motion);child.setGraphicsEffect(effect)
        effect.setEnabled(True);effect.setProgress(.7);image=parent.grab().toImage()
        bounds=marker_bounds(image);self.assertIsNotNone(bounds)
        ratio=parent.devicePixelRatioF()
        self.assertGreaterEqual(bounds[0],round(46*ratio));self.assertLess(bounds[2],round(246*ratio))
        self.assertGreaterEqual(bounds[1],round(104*ratio));self.assertLess(bounds[3],round(324*ratio))
        parent.hide();parent.deleteLater()

if __name__=='__main__':unittest.main()
