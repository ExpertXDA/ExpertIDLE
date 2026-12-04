"""Real Qt coverage for qt.6 materials and full-surface motion; no GUI mocks."""
from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt, QPoint, QRectF, QEvent, QCoreApplication
from PySide6.QtGui import QImage,QPainter,QColor,QPixmap
from PySide6.QtWidgets import QApplication,QDialog,QLabel,QVBoxLayout,QWidget,QComboBox,QFrame
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.documents import Document
from expertidle.qtui.window import Window
from expertidle.qtui.design import apply_style,Motion
from expertidle.qtui.materials import enabled,density,paint_material,paint_scene,GlassCard,GlassDock,DialogMaterial,stylesheet
from expertidle.qtui.surface_motion import SurfaceEffect,Dismissal,prepare_combo
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.qtui.panes import Palette
from expertidle.qtui.feedback import MotionMenu


class MaterialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def surface(self,settings):
        m=Motion();m.configure(settings)
        image=QImage(120,100,QImage.Format.Format_ARGB32_Premultiplied);image.fill(Qt.GlobalColor.transparent)
        painter=QPainter(image);paint_material(painter,image.rect(),m);painter.end()
        return image
    def test_default_material_is_translucent(self):
        self.assertLess(self.surface({}).pixelColor(60,50).alpha(),255)
    def test_density_changes_real_alpha(self):
        self.assertLess(self.surface({'glass_density':.65}).pixelColor(60,50).alpha(),self.surface({'glass_density':.95}).pixelColor(60,50).alpha())
    def test_disabled_glass_is_opaque(self):self.assertEqual(self.surface({'glass_enabled':False}).pixelColor(60,50).alpha(),255)
    def test_full_density_is_opaque(self):self.assertEqual(self.surface({'glass_density':1.}).pixelColor(60,50).alpha(),255)
    def test_high_contrast_is_opaque(self):self.assertEqual(self.surface({'high_contrast':True}).pixelColor(60,50).alpha(),255)
    def test_density_clamps_settings(self):
        m=Motion();m.configure({'glass_density':0.});self.assertEqual(density(m),.65)
        m.configure({'glass_density':2.});self.assertEqual(density(m),1.)
    def test_high_contrast_disables_glass_styles(self):self.assertEqual(stylesheet({'high_contrast':True}),'')
    def test_disabling_glass_removes_alpha_styles(self):self.assertEqual(stylesheet({'glass_enabled':False}),'')
    def test_scene_flat_fallback(self):
        m=Motion();m.configure({'glass_enabled':False});image=QImage(160,100,QImage.Format.Format_ARGB32_Premultiplied)
        p=QPainter(image);paint_scene(p,image.rect(),m);p.end();self.assertEqual(image.pixelColor(30,60).name(),'#090b12')
    def test_material_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            settings=Settings(Path(d));settings.data.update(glass_density=.71,glass_enabled=False);settings.save()
            restored=Settings(Path(d));self.assertEqual(restored.data['glass_density'],.71);self.assertFalse(restored.data['glass_enabled'])


class GlassWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.errors=[];self.extras=[]
        self.oldhook=sys.excepthook;sys.excepthook=lambda k,e,t:self.errors.append(f'{k.__name__}: {e}')
        self.window=Window(Settings(Path(self.temp.name)/'profile'),restore=False,start_kernel=False)
        self.window.motion.quality='full';self.window.show();QTest.qWait(50)
    def tearDown(self):
        try:
            for widget in self.extras:
                if isValid(widget):widget.close();widget.deleteLater()
            self.window.shutdown();self.window.hide();self.window.deleteLater()
            QTest.qWait(35);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.oldhook;self.temp.cleanup()
    def keep(self,w):self.extras.append(w);return w
    def wait_for(self,predicate,ms=1500):
        import time
        end=time.monotonic()+ms/1000
        while not predicate() and time.monotonic()<end:QTest.qWait(10)
        self.assertTrue(predicate(),'Expected Qt transition state was not reached')
    def palette(self):
        p=self.keep(Palette(self.window,self.window.motion,'Команды',[('Сохранить','Ctrl+S',lambda:None)]));p.show();self.wait_for(lambda:p.graphicsEffect() is not None and not p.graphicsEffect().isEnabled());return p
    def prefs(self,page='appearance'):
        p=self.keep(PreferencesDialog(self.window,self.window.data,page));p.show();self.wait_for(lambda:p.graphicsEffect() is not None and not p.graphicsEffect().isEnabled());return p
    def test_docks_use_material_class(self):self.assertTrue(all(isinstance(d,GlassDock) for d in self.window.docks.values()))
    def test_material_preference_cancel_isolated(self):
        p=self.prefs();old=dict(self.window.data);p.glass_density.setValue(65);p.checks['glass_enabled'].setChecked(False);p.reject()
        self.assertEqual(self.window.data,old);self.assertTrue(self.window.motion.glass_enabled)
    def test_material_preference_applies(self):
        p=self.prefs();p.glass_density.setValue(72);self.window.apply_preferences(p.values())
        self.assertEqual(self.window.motion.glass_density,.72);self.assertEqual(Settings(self.window.settings.directory).data['glass_density'],.72)
    def test_click_during_tab_reflow_selects_visible_document(self):
        a=self.window.add_document(Document(text='',title='visible-a.py'))
        self.window.add_document(Document(text='',title='visible-b.py'))
        bar=self.window.tabs.tabBar();source=self.window.tabs.indexOf(a)
        point=bar.tabRect(source).center();bar.moveTab(source,0)
        self.assertTrue(bar._entries)
        QTest.mouseClick(bar,Qt.MouseButton.LeftButton,pos=point)
        self.assertIs(self.window.tabs.currentWidget(),a)
    def test_settings_scroll_page_has_no_opaque_autofill(self):
        p=self.prefs();scroll=p.pages.currentWidget()
        self.assertFalse(scroll.viewport().autoFillBackground());self.assertFalse(scroll.widget().autoFillBackground())
    def test_font_popup_has_real_readable_material(self):
        p=self.prefs('editor')
        if not p.font_combo.count():
            self.skipTest('The Qt platform exposes no system fonts')
        p.font_combo.showPopup();popup=QWidget.window(p.font_combo.view())
        self.wait_for(lambda:popup.graphicsEffect() is not None and not popup.graphicsEffect().isEnabled())
        image=popup.grab().toImage();ratio=popup.devicePixelRatioF()
        self.assertGreater(image.pixelColor(round(40*ratio),round((popup.height()-8)*ratio)).alpha(),230)
        self.assertLessEqual(popup.width(),692);p.font_combo.hidePopup()
    def test_density_slider_disabled_without_glass(self):
        p=self.prefs();p.checks['glass_enabled'].setChecked(False);self.assertFalse(p.glass_density.isEnabled())
    def test_palette_background_updates_after_output(self):
        p=self.palette();before=p._dimmer.image.pixmap().cacheKey();count=p._dimmer.refresh_count
        self.window.console.output.append('Подложка обновилась 123\n');QTest.qWait(220)
        self.assertGreater(p._dimmer.refresh_count,count);self.assertNotEqual(p._dimmer.image.pixmap().cacheKey(),before)
    def test_live_backdrop_coalesces_burst(self):
        p=self.palette();count=p._dimmer.refresh_count
        for i in range(50):self.window.console.output.append(str(i)+'\n')
        QTest.qWait(260);self.assertLessEqual(p._dimmer.refresh_count-count,3);self.assertGreater(p._dimmer.refresh_count,count)
    def test_live_backdrop_idle_has_no_refresh_timer(self):
        p=self.palette();self.wait_for(lambda:not self.window.editor().analysis_timer.isActive() and self.window.analysis.process is None and self.window.analysis.requests.empty() and self.window.analysis.results.empty(),5000)
        self.wait_for(lambda:not self.window.motion.active,5000)
        QTest.qWait(220);count=p._dimmer.refresh_count;QTest.qWait(330)
        self.assertFalse(p._dimmer.timer.isActive());self.assertEqual(p._dimmer.refresh_count,count)
    def test_backdrop_shutdown_disconnects(self):
        p=self.palette();back=p._dimmer;p.close();self.assertTrue(back._closed);self.assertEqual(back._connections,[])
        self.window.console.output.append('after close\n');QTest.qWait(160);self.assertFalse(p.isVisible())
    def test_backdrop_never_blurs_search_field(self):
        p=self.palette();self.assertIsNone(p.search.graphicsEffect());self.assertIsNone(p.items.graphicsEffect())
    def test_palette_has_real_surface_opening(self):
        p=self.keep(Palette(self.window,self.window.motion,'Команды',[('x','',lambda:None)]));p.show();self.wait_for(lambda:isinstance(p.graphicsEffect(),SurfaceEffect) and (id(p.graphicsEffect()),b'progress') in self.window.motion.active)
        effect=p.graphicsEffect();samples=[effect.progress];animation=self.window.motion.active.get((id(effect),b'progress'));self.assertIsNotNone(animation)
        animation.valueChanged.connect(lambda value:samples.append(float(value)))
        self.wait_for(lambda:not effect.isEnabled());self.assertTrue(any(0<v<1 for v in samples))
    def test_surface_disables_effect_when_settled(self):
        p=self.palette();self.assertFalse(p.graphicsEffect().isEnabled());self.assertEqual(p.graphicsEffect().progress,1.)
    def test_reduced_motion_finishes_surface(self):
        p=self.keep(Palette(self.window,self.window.motion,'Команды',[('x','',lambda:None)]));p.show();QTest.qWait(25)
        self.window.motion.set_reduced(True);self.assertEqual(p.graphicsEffect().progress,1.);self.assertFalse(p.graphicsEffect().isEnabled())
    def test_popup_action_does_not_wait_for_fade(self):
        calls=[];p=self.keep(Palette(self.window,self.window.motion,'Команды',[('x','',lambda:calls.append('done'))]));p.show();QTest.qWait(30)
        p.activate();QTest.qWait(10);self.assertEqual(calls,['done']);self.assertFalse(p.isVisible())
    def test_dismissal_does_not_intercept_mouse(self):
        p=self.palette();p.close();ghosts=[g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished]
        self.assertTrue(ghosts);self.assertTrue(all(g.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) for g in ghosts))
        self.assertTrue(all(g.focusPolicy()==Qt.FocusPolicy.NoFocus for g in ghosts))
    def test_dismissal_releases_after_finish(self):
        p=self.palette();p.close();self.wait_for(lambda:not [g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished],1500)
        self.assertFalse([g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished])
    def test_reopen_cancels_old_ghost(self):
        p=self.palette();p.close();p.show();QTest.qWait(35)
        self.assertFalse([g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished and g.owner==id(p)])
    def test_unowned_dialog_not_modified(self):
        p=self.keep(QDialog());p.show();QTest.qWait(35);self.assertIsNone(p.graphicsEffect())
    def test_dialog_material_is_below_content(self):
        p=self.prefs();layer=self.window.surface_transitions.materials[id(p)]
        self.assertIsInstance(layer,DialogMaterial);self.assertTrue(layer.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents));self.assertIsNone(p.font_combo.graphicsEffect())
    def test_dialog_material_is_live(self):
        p=self.prefs();layer=self.window.surface_transitions.materials[id(p)];before=layer.refresh_count
        self.window.console.output.append('live dialog background\n');QTest.qWait(240);self.assertGreater(layer.refresh_count,before)
    def test_dialog_material_idle_stops_timer(self):
        p=self.prefs();layer=self.window.surface_transitions.materials[id(p)]
        # A newly opened example still has async diagnostics. Their model changes
        # legitimately invalidate the live material and are not an idle state.
        self.wait_for(lambda:not self.window.editor().analysis_timer.isActive() and self.window.analysis.process is None and self.window.analysis.requests.empty() and self.window.analysis.results.empty(),5000)
        self.wait_for(lambda:not layer.timer.isActive(),1500)
        QTest.qWait(220);count=layer.refresh_count
        QTest.qWait(330);self.assertEqual(layer.refresh_count,count);self.assertFalse(layer.timer.isActive())
    def test_dialog_cancel_keeps_buffer_and_history(self):
        editor=self.window.editor();before=editor.toPlainText();p=self.prefs();p.reject();self.assertEqual(editor.toPlainText(),before)
    def test_settings_page_transition_is_real_and_finite(self):
        p=self.prefs();p.navigation.setCurrentRow(1);page=p.pages.currentWidget();self.assertIsInstance(page.graphicsEffect(),SurfaceEffect)
        self.assertLess(page.graphicsEffect().progress,1.);self.wait_for(lambda:not page.graphicsEffect().isEnabled())
    def test_settings_page_no_nested_effect_during_open(self):
        p=self.keep(PreferencesDialog(self.window,self.window.data));p.show();QTest.qWait(25);p.navigation.setCurrentRow(1)
        effect=p.pages.currentWidget().graphicsEffect();self.assertTrue(effect is None or not effect.isEnabled())
    def test_combo_keeps_native_model_and_delegate(self):
        p=self.prefs('editor');combo=p.font_combo;model=combo.model();delegate=combo.view().itemDelegate();prepare_combo(combo)
        combo.showPopup();QTest.qWait(50);self.assertIs(combo.model(),model);self.assertIs(combo.view().itemDelegate(),delegate);combo.hidePopup()
    def test_combo_popup_is_animated(self):
        p=self.prefs('motion');p.quality.showPopup();QTest.qWait(35);popup=QWidget.window(p.quality.view())
        self.assertIsInstance(popup.graphicsEffect(),SurfaceEffect);self.assertLess(popup.graphicsEffect().progress,1.);p.quality.hidePopup()
    def test_combo_escape_preserves_value(self):
        p=self.prefs('motion');value=p.quality.currentIndex();p.quality.showPopup();QTest.qWait(40)
        QTest.keyClick(p.quality.view(),Qt.Key.Key_Escape);self.assertEqual(p.quality.currentIndex(),value)
    def test_menu_native_action_still_fires_once(self):
        hits=[];menu=self.keep(MotionMenu(self.window));action=menu.addAction('Сохранить');action.triggered.connect(lambda:hits.append(1))
        menu.popup(self.window.mapToGlobal(QPoint(120,80)));QTest.qWait(50);menu.setActiveAction(action);QTest.keyClick(menu,Qt.Key.Key_Return);QTest.qWait(20)
        self.assertEqual(hits,[1]);self.assertFalse(menu.isVisible())
    def test_menu_full_surface_animated(self):
        menu=self.keep(MotionMenu(self.window));menu.addAction('Открыть');menu.popup(self.window.mapToGlobal(QPoint(120,80)));QTest.qWait(35)
        self.assertIsInstance(menu.graphicsEffect(),SurfaceEffect);self.assertLess(menu.graphicsEffect().progress,1.)
    def test_reorder_never_captures_bitmap(self):
        w=self.window;editor=w.add_document(Document(text='x=5',saved_text='x=5',title='second.py'));bar=w.tabs.tabBar()
        with patch.object(bar,'grab',side_effect=AssertionError('raster capture forbidden')):bar.moveTab(w.tabs.indexOf(editor),0)
        self.assertTrue(bar._entries);self.assertFalse(any(isinstance(v,QPixmap) for e in bar._entries for v in e.values()))
    def test_close_tab_never_captures_bitmap(self):
        w=self.window;editor=w.add_document(Document(text='x=5',saved_text='x=5',title='second.py'));bar=w.tabs.tabBar()
        with patch.object(bar,'grab',side_effect=AssertionError('raster capture forbidden')):w.close_tab(w.tabs.indexOf(editor))
        self.assertTrue(bar._entries);self.assertEqual(w.tabs.count(),1)
        self.assertTrue(bar._dismissal.isVisible())
        self.assertEqual(bar._dismissal.entry['identity'],editor.model.identity)
    def test_last_tab_animates_over_welcome_and_respects_reduced_motion(self):
        w=self.window;bar=w.tabs.tabBar()
        self.assertEqual(bar.count(),1)
        w.close_tab(0)
        self.assertIs(w.workspace_stack.currentWidget(),w.welcome)
        self.assertTrue(bar.isHidden() or not bar.isVisible())
        ghost=bar._dismissal
        self.assertTrue(ghost.isVisible())
        self.assertTrue(ghost.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        w.motion.set_reduced(True)
        self.assertIsNone(bar._dismissal)
        self.assertFalse(ghost.isVisible())
    def test_tab_open_and_close_have_independent_profiles(self):
        w=self.window;bar=w.tabs.tabBar();w.motion.policy['tab_animations']=False
        editor=w.add_document(Document(title='independent.py'))
        self.assertEqual(bar._opening_identity,editor.model.identity)
        self.assertTrue(bar.reflow<1.)
        w.close_tab(w.tabs.indexOf(editor))
        self.assertIsNone(bar._opening_identity)
        self.assertIsNotNone(bar._dismissal)
        self.wait_for(lambda:bar._dismissal is None)
    def test_reorder_retarget_preserves_model_identity(self):
        w=self.window
        for i in range(3):w.add_document(Document(text=str(i),saved_text=str(i),title=f'test{i}.py'))
        bar=w.tabs.tabBar();before={e.model.identity:e.toPlainText() for e in w.editors()}
        bar.moveTab(3,0);bar.moveTab(2,0);bar.moveTab(0,3)
        self.wait_for(lambda:not bar._entries)
        self.assertEqual(before,{e.model.identity:e.toPlainText() for e in w.editors()});self.assertFalse(bar._entries)
    def test_dock_target_moves_smoothly(self):
        preview=self.window.dock_preview;preview.set_target(QRectF(70,150,300,250),'Слева');preview.set_target(QRectF(700,150,300,250),'Справа')
        self.assertLess(preview.zone.x(),705)
        self.wait_for(lambda:not any(k[0]==id(preview) for k in self.window.motion.active),2000)
        self.assertEqual(preview.zone.x(),705.);preview.finish()
    def test_dock_preview_reduced_is_immediate(self):
        self.window.motion.set_reduced(True);preview=self.window.dock_preview
        preview.set_target(QRectF(70,150,300,250),'Слева');preview.set_target(QRectF(700,150,300,250),'Справа')
        self.assertEqual(preview.zone.x(),705.);preview.finish()
    def test_no_new_execution_on_visual_controls(self):
        p=self.prefs();p.glass_density.setValue(65);p.navigation.setCurrentRow(2);p.preview.preview()
        self.assertIsNone(self.window.kernel.process)
    def test_hidden_root_finishes_surface_effects(self):
        p=self.palette();p.close();self.window.hide()
        self.assertFalse([g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished])

if __name__=='__main__':unittest.main()
