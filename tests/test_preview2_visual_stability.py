"""Real Qt regression and native source/PE contracts. No Computer Use.

Native mask state is tested on Qt even on offscreen; this does not validate DWM.
Win32 painting/controls require the supplied native harness for Windows acceptance.
"""
from __future__ import annotations
import os, tempfile, time, unittest, weakref
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt, QEvent, QPoint, QRectF
from PySide6.QtGui import QRegion, QColor
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QLabel, QWidget
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.qtui.window import Window
from expertidle.qtui.design import Motion, Button, apply_style
from expertidle.qtui.surface_motion import SurfaceEffect
from expertidle.qtui.materials import bounded_snapshot
from expertidle.documents import Document
ROOT=Path(__file__).resolve().parents[1]

class NativeInstallerVisualContracts(unittest.TestCase):
    def setUp(self):
        self.code=(ROOT/'windows/native/setup_host.c').read_text()
        self.style=(ROOT/'windows/native/visual_style.h').read_text()
    def test_every_button_clears_entire_rectangle_before_face(self):
        s=self.style[self.style.index('static void draw_visual_button'):]
        self.assertLess(s.index('brush_rect(dc,r,parent)'),s.index('smooth_box(dc,face'))
    def test_antialias_system_gdiplus(self):
        self.assertIn('GdipSetSmoothingMode(g,4)',self.style)
        from tools.inspect_native_setup import inspect
        r=inspect(ROOT/'windows/ExpertIDLE.SetupHost.exe')
        self.assertIn('gdiplus.dll',r['imports']);self.assertEqual(r['clr_directory'],[0,0])
    def test_no_stock_focus_dots(self):
        self.assertNotIn('CreatePen(2',self.code);self.assertIn('WM_QUERYUISTATE',self.style)
    def test_real_checkbox_semantics_preserved(self):
        self.assertIn('ID_DESKTOP);visual_attach(desktop,ID_DESKTOP,1)',self.code)
        self.assertIn('SendMessageW(w,BM_GETCHECK,0,0)',self.style)
    def test_hover_finite_and_destroyed(self):
        self.assertIn('if(t>=1.f)KillTimer(w,BTN_TIMER)',self.style)
        self.assertIn('if(msg==0x82)',self.style);self.assertIn('CallWindowProcW(original',self.style)
    def test_opacity_before_show_and_no_switch_back(self):
        s=self.code[self.code.index('void start(void)'):]
        self.assertLess(s.index('SetLayeredWindowAttributes(main_window,0,0,2)'),s.index('ShowWindow(main_window,5)'))
        self.assertNotIn('&~(IPTR)0x80000',self.code)
    def test_windows_redrawn_before_reveal(self):
        s=self.code[self.code.index('static void present_aux'):]
        self.assertLess(s.index('RedrawWindow'),s.index('ShowWindow'))
    def test_progress_invalidates_only_track(self):
        self.assertIn('InvalidateRect(main_window,&band,0)',self.code)
        self.assertIn('IntersectClipRect(mem,ps.rect.left',self.code)
    def test_edit_fields_have_themed_frames(self):
        self.assertIn('field_border(dc,rect(16,y+41',self.code)
        self.assertIn('field_attach(dest_edit);field_attach(python_edit)',self.code)
    def test_only_precompiled_setup_no_runtime_compiler(self):
        for file in ('windows/native/setup_host.c','windows/native/visual_style.h','windows/setup_extract.ps1.in'):
            s=(ROOT/file).read_text().lower()
            self.assertNotIn('add-type',s);self.assertNotIn('csc.exe',s)

class PaintStabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();settings=Settings(Path(self.temp.name))
        settings.data['first_run_complete']=True
        self.window=Window(settings,restore=False);self.window.show();QTest.qWait(70);self.extra=[]
    def tearDown(self):
        for d in self.extra:
            if isValid(d):d.hide();d.deleteLater()
        self.window.shutdown();self.window.hide();self.window.deleteLater();QTest.qWait(35);self.temp.cleanup()
    def wait(self,test,ms=2500):
        limit=time.monotonic()+ms/1000
        while not test() and time.monotonic()<limit:QTest.qWait(10)
        self.assertTrue(test())
    def dialog(self):
        d=QDialog(self.window);d.resize(400,220);QVBoxLayout(d).addWidget(QLabel('Чёткий текст'))
        self.extra.append(d);return d
    def test_main_transition_preexists_first_show(self):
        self.assertIsNotNone(self.window.window_transition)
    def test_page_never_captures_whole_surface(self):
        editor=self.window.editor();effect=editor.graphicsEffect()
        self.window.pane_motion.reveal(editor)
        effect=editor.graphicsEffect();effect.setProgress(.3);effect.setEnabled(True)
        with patch.object(SurfaceEffect,'sourcePixmap',side_effect=AssertionError('page copied')):
            image=editor.grab();self.assertFalse(image.isNull())
        self.assertEqual(effect.source_captures,0)
    def test_repeated_visible_signal_does_not_restart_animation(self):
        w=self.window;dock=w.docks['debug'];w.show_dock('debug');QTest.qWait(15)
        effect=dock.widget().graphicsEffect();effect.setProgress(.4);started=w.pane_motion.started
        w.pane_motion.reveal(dock.widget());self.assertGreaterEqual(effect.progress,.4);self.assertEqual(w.pane_motion.started,started)
    def test_rapid_tabs_preserve_buffer_selection_and_undo(self):
        w=self.window;a=w.add_document(Document(text='value = 42\n',title='a.py'));b=w.add_document(Document(text='print(42)\n',title='b.py'))
        a.moveCursor(a.textCursor().MoveOperation.End);a.insertPlainText('# сохранено\n')
        for n in range(20):w.tabs.setCurrentWidget(a if n%2 else b)
        self.assertEqual(a.toPlainText(),'value = 42\n# сохранено\n');a.undo();self.assertEqual(a.toPlainText(),'value = 42\n')
    def test_native_mask_has_no_full_rect_at_progress_zero(self):
        d=self.dialog();d.ensurePolished();e=SurfaceEffect(d,self.window.motion);e.native_mask=True;e.prime()
        self.assertFalse(e.isEnabled());self.assertFalse(d.mask().contains(QPoint(100,100)))
        e.setProgress(.5);self.assertTrue(d.mask().contains(d.rect().center()));self.assertFalse(d.mask().contains(QPoint(1,1)))
        e.settle();self.assertTrue(d.mask().isEmpty());self.assertFalse(e.mask_active)
    def test_native_mask_preserves_original_shape(self):
        d=self.dialog();d.setMask(QRegion(8,8,350,180));e=SurfaceEffect(d,self.window.motion);e.native_mask=True
        e.prime();e.setProgress(.4);e.settle();self.assertEqual(d.mask(),QRegion(8,8,350,180))
    def test_reopen_finishes_old_ghost_synchronously(self):
        d=self.dialog();d.show();QTest.qWait(40);d.hide();d.show()
        ghosts=self.window.surface_transitions.ghosts
        self.assertFalse([g for g in ghosts if isValid(g) and not g.finished and g.owner==id(d)])
    def test_reduced_motion_clears_active_mask(self):
        d=self.dialog();e=SurfaceEffect(d,self.window.motion);e.native_mask=True;e.open()
        self.window.motion.set_reduced(True);self.assertEqual(e.progress,1.);self.assertTrue(d.mask().isEmpty())
    def test_bounded_snapshot_does_not_grab_full_dpr(self):
        with patch.object(QWidget,'grab',side_effect=AssertionError('large intermediate grab')):
            image=bounded_snapshot(self.window,640)
        self.assertLessEqual(image.width(),640);self.assertLessEqual(image.height(),1000);self.assertFalse(image.isNull())
    def test_primary_icon_renderer_cached_and_bounded(self):
        button=Button('Запустить',glyph='play',motion=self.window.motion);self.extra.append(button)
        first=button.cached_glyph('play','#79DFFF')
        for _ in range(30):self.assertIs(button.cached_glyph('play','#79DFFF'),first)
        for color in range(32):button.cached_glyph('play',f'#{color:06x}')
        self.assertLessEqual(len(button._glyph_cache),8)
    def test_noop_animation_not_added(self):
        motion=Motion();button=Button('x',motion=motion);self.extra.append(button)
        self.assertIsNone(motion.animate(button,b'hover',button.hover,200));self.assertFalse(motion.active)
    def test_one_settings_button_and_independent_panels(self):
        w=self.window;self.assertEqual(len([b for b in w.findChildren(Button) if b.glyph=='settings']),1)
        self.assertIsNot(w.docks['variables'],w.docks['debug'])
        w.show_dock('variables');variables=w.variables;w.show_dock('debug');self.assertIs(w.variables,variables)
    def test_hidden_panels_stop_transitions(self):
        w=self.window;w.show_dock('debug');QTest.qWait(10);w.docks['debug'].hide()
        e=w.docks['debug'].widget().graphicsEffect();self.assertFalse(e.isEnabled())
    def test_quick_close_after_zero_opacity_dispatches_once(self):
        t=self.window.window_transition;t.motion.cancel(t,b'levelValue');t.set_level(0.);called=[]
        self.assertTrue(t.close_after(lambda:called.append(1)));t.complete_close();t.complete_close();QTest.qWait(10)
        self.assertEqual(called,[1])
    def test_dialog_no_empty_opaque_gray_background_at_first_show(self):
        d=self.dialog();d.ensurePolished();self.assertTrue(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertEqual(d.palette().window().color().alpha(),0)
        d.show();d.graphicsEffect().setProgress(0.);image=d.grab().toImage()
        # top-level backing is not an opaque black placeholder in this Qt backend.
        self.assertEqual(image.pixelColor(1,1).alpha(),0)

class NativePainterAdapterTests(unittest.TestCase):
    """Same C geometry and paint; Qt raster test double, NOT Windows screenshots."""
    @classmethod
    def setUpClass(cls):
        import subprocess,ctypes
        from tools.render_native_style import CALLBACK
        cls.app=QApplication.instance() or QApplication([]);cls.temp=tempfile.TemporaryDirectory()
        so=Path(cls.temp.name)/('painter.dll' if os.name=='nt' else 'painter.so')
        from tools.native_test_build import build_shared
        build_shared(ROOT/'tests/native_paint_bridge.c',so,['eid_paint_callback','eid_layout','eid_render'],paint_adapter=True)
        cls.lib=ctypes.CDLL(str(so));cls.lib.eid_paint_callback.argtypes=[CALLBACK]
    @classmethod
    def tearDownClass(cls):
        from tools.native_test_build import unload_shared
        unload_shared(cls.lib);cls.temp.cleanup()
    def render(self,control=112,state=0,dpi=96):
        from tools.render_native_style import RenderAdapter
        adapter=RenderAdapter(self.lib,dpi)
        try:
            self.lib.eid_render(control,state)
        finally:adapter.painter.end()
        self.assertFalse(adapter.errors)
        w,h=adapter.geometry[control][2:];return adapter.image.copy(0,0,w,h)
    def test_square_corners_cleared_at_all_scales_and_states(self):
        for dpi in (96,120,144,168,192,240):
            for state in (0,1,2,4,16):
                im=self.render(state=state,dpi=dpi)
                for x,y in ((0,0),(im.width()-1,0),(0,im.height()-1),(im.width()-1,im.height()-1)):
                    self.assertEqual(im.pixelColor(x,y).name(),'#090b12')
    def test_secondary_corners_match_panel(self):
        for state in (0,1,2,4,16):self.assertEqual(self.render(113,state).pixelColor(0,0).name(),'#131521')
    def test_hover_press_and_disabled_are_distinct(self):
        images=[self.render(state=s) for s in (0,1,2,4)]
        values=[bytes(image.constBits()) for image in images]
        self.assertEqual(len(set(values)),4)
    def test_toggle_checked_and_unchecked_differ(self):
        self.assertNotEqual(self.render(118,0),self.render(118,32))
    def test_keyboard_focus_distinguishable(self):
        self.assertNotEqual(self.render(state=0),self.render(state=16))

if __name__=='__main__':unittest.main()
