"""Actual QWidget/QTest regression cases, not mocks of rendering."""
from __future__ import annotations
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint,QRectF
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication,QGraphicsBlurEffect,QTabBar,QDialog
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style,Motion,Button,VectorMark,FocusBorder
from expertidle.qtui.window import Window
from expertidle.qtui.panes import Palette
from expertidle.qtui.preferences import PreferencesDialog,MotionCombo
from expertidle.qtui.update_dialog import UpdateDialog,process_alive
from expertidle.documents import Document
from expertidle.storage import Settings,TextFile
from tests.test_distribution import package,archive


class VisualExperienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda kind,error,tb:self.errors.append(f'{kind.__name__}: {error}')
        self.window=Window(Settings(self.root/'profile'),restore=False);self.window.show();QTest.qWait(90);self.extras=[]
    def tearDown(self):
        try:
            for widget in self.extras:
                try:widget.close();widget.deleteLater()
                except RuntimeError:pass
            self.window.shutdown();self.window.hide();self.window.deleteLater();QTest.qWait(40);self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.old_hook;self.temp.cleanup()
    def keep(self,widget):self.extras.append(widget);return widget
    def palette(self):
        p=self.keep(Palette(self.window,self.window.motion,'Палитра команд',[('Запустить','F5',lambda:None)],modes={
            'Команды':[('Запустить','F5',lambda:None)],'Файлы':[('main.py','Python',lambda:None)],'Настройки':[('Шрифт кода','',lambda:None)]}))
        p.show();QTest.qWait(230);return p
    def test_palette_modes_have_real_entries(self):
        p=self.palette();p.set_mode('Файлы');self.assertEqual(p.items.item(0).text(),'main.py');self.assertTrue(p.mode_buttons['Файлы'].isChecked())
    def test_palette_settings_search(self):
        p=self.palette();p.set_mode('Настройки');p.search.setText('шрифт');self.assertEqual(p.items.item(0).text(),'Шрифт кода')
    def test_palette_ctrl_tab_cycles_modes(self):
        p=self.palette();QTest.keyClick(p.search,Qt.Key.Key_Tab,Qt.KeyboardModifier.ControlModifier);self.assertEqual(p.mode,'Файлы')
    def test_palette_empty_results_cannot_execute(self):
        p=self.palette();p.search.setText('not-here');p.activate();self.assertFalse(p._accepted_action);self.assertTrue(p.isVisible())
    def test_palette_action_fires_once(self):
        calls=[];p=self.keep(Palette(self.window,self.window.motion,'Команды',[('Test','',lambda:calls.append(1))]));p.show();QTest.qWait(60)
        p.activate();p.activate();QTest.qWait(30);self.assertEqual(calls,[1])
    def test_palette_blur_is_only_on_backdrop(self):
        p=self.palette();self.assertIsInstance(p._dimmer.image.graphicsEffect(),QGraphicsBlurEffect);self.assertIsNone(p.search.graphicsEffect())
    def test_palette_blur_toggle_is_respected(self):
        self.window.motion.policy['palette_blur']=False;p=self.palette();self.assertEqual(p._dimmer.image.graphicsEffect().blurRadius(),0)
    def test_palette_shadow_toggle_is_respected(self):
        self.window.motion.policy['soft_shadows']=False;p=self.palette();self.assertIsNone(p.findChild(__import__('PySide6.QtWidgets',fromlist=['QFrame']).QFrame,'command_surface').graphicsEffect())
    def test_palette_escape_cleans_backdrop(self):
        p=self.palette();QTest.keyClick(p.search,Qt.Key.Key_Escape);QTest.qWait(30);self.assertIsNone(p._dimmer);self.assertFalse(p.isVisible())
    def test_palette_fits_compact_window(self):
        self.window.resize(1000,700);p=self.palette();self.assertLessEqual(p.width(),self.window.width());self.assertGreater(p.items.viewport().height(),100)
    def prefs(self,page='appearance'):
        p=self.keep(PreferencesDialog(self.window,self.window.data,page));p.show();QTest.qWait(60);return p
    def test_settings_are_categorised(self):
        p=self.prefs();self.assertEqual(p.navigation.count(),3);p.navigation.setCurrentRow(2);self.assertEqual(p.pages.currentIndex(),2)
    def test_settings_cancel_has_no_global_side_effect(self):
        p=self.prefs();old=dict(self.window.data);p.checks['reduced_motion'].setChecked(True);p.speed.setValue(180);p.reject()
        self.assertEqual(self.window.data,old);self.assertFalse(self.window.motion.reduced)
    def test_settings_values_include_motion_policies(self):
        p=self.prefs();p.checks['aurora_enabled'].setChecked(False);p.quality.setCurrentIndex(2);p.speed.setValue(140)
        values=p.values();self.assertEqual(values['motion_quality'],'economy');self.assertFalse(values['aurora_enabled']);self.assertEqual(values['motion_speed'],1.4)
    def test_settings_changes_apply_and_persist(self):
        p=self.prefs();p.indent.setValue(2);p.checks['high_contrast'].setChecked(True);self.window.apply_preferences(p.values())
        self.assertEqual(Settings(self.window.settings.directory).data['indent_width'],2);self.assertTrue(self.window.data['high_contrast']);self.assertIn('8097B5',self.window.styleSheet())
    def test_minimap_toggle_is_immediate(self):
        self.window.apply_preferences({'minimap':False});self.assertTrue(self.window.editor().minimap.isHidden())
        self.window.apply_preferences({'minimap':True});self.assertFalse(self.window.editor().minimap.isHidden())
    def test_settings_preview_does_not_start_python(self):
        p=self.prefs('motion');p.preview.preview();QTest.qWait(100);self.assertTrue(p.preview.run._busy);self.assertIsNone(self.window.kernel.process)
    def test_combo_keyboard_preserves_values(self):
        p=self.prefs('motion');p.quality.setFocus();p.quality.setCurrentIndex(0);QTest.keyClick(p.quality,Qt.Key.Key_Down);self.assertEqual(p.quality.currentData(),'full')
    def test_motion_full_quality_does_not_auto_degrade(self):
        m=Motion();m.configure({'motion_quality':'full'});clock=1.
        for _ in range(20):clock+=.07;m.observe_frame(clock)
        self.assertFalse(m.economy)
    def test_motion_explicit_economy_is_sticky(self):
        m=Motion();m.configure({'motion_quality':'economy'});clock=1.
        for _ in range(200):clock+=.016;m.observe_frame(clock)
        self.assertTrue(m.economy)
    def test_stale_project_git_result_is_discarded(self):
        self.window.receive_git({'action':'status','scope':'/different-project','root':'/different-project','branch':'wrong','items':[]})
        self.assertNotEqual(self.window.branch_status.text(),'wrong')
    def test_git_unavailable_clears_old_branch(self):
        self.window.branch_status.setText('old');self.window.branch_status.show()
        self.window.receive_git({'action':'status','error':'not a repository'})
        self.assertTrue(self.window.branch_status.isHidden());self.assertIsNone(self.window.git_root)
    def test_vector_dock_icons_are_live_widgets(self):
        self.assertTrue(self.window.docks['variables'].titleBarWidget().findChildren(VectorMark))
    def test_reorder_preserves_identity_and_source(self):
        e=self.window.add_document(Document(text='x=5',title='new.py'));bar=self.window.tabs.tabBar();index=self.window.tabs.indexOf(e)
        bar.moveTab(index,0);self.assertIs(self.window.tabs.widget(0),e);self.assertEqual(e.toPlainText(),'x=5');self.assertEqual(bar.tabData(0),e.model.identity)
    def test_reorder_has_finite_vector_geometry(self):
        e=self.window.add_document(Document(text='x=5',title='new.py'));bar=self.window.tabs.tabBar();bar.moveTab(self.window.tabs.indexOf(e),0)
        self.assertTrue(bar._entries);self.assertTrue(all('icon' in entry and 'rect' in entry for entry in bar._entries))
        deadline=time.monotonic()+2
        while bar._entries and time.monotonic()<deadline:QTest.qWait(10)
        self.assertFalse(bar._entries)
    def test_reorder_disable_is_immediate(self):
        self.window.motion.policy['tab_animations']=False;e=self.window.add_document(Document(text=''));bar=self.window.tabs.tabBar();bar.moveTab(self.window.tabs.indexOf(e),0)
        self.assertFalse(bar._entries);self.assertIs(self.window.tabs.widget(0),e)
    def test_reduced_motion_during_reorder_keeps_pages(self):
        e=self.window.add_document(Document(text='x=5'));bar=self.window.tabs.tabBar();bar.moveTab(self.window.tabs.indexOf(e),0);self.window.motion.set_reduced(True);QTest.qWait(30)
        self.assertFalse(bar._entries);self.assertIs(self.window.tabs.widget(0),e)
    def test_dirty_close_cancel_does_not_reorder_or_lose_source(self):
        from PySide6.QtWidgets import QMessageBox
        e=self.window.add_document(Document(text='keep me',saved_text=''));idx=self.window.tabs.indexOf(e)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel):self.window.close_tab(idx)
        self.assertIs(self.window.tabs.widget(idx),e);self.assertEqual(e.toPlainText(),'keep me')
    def test_dock_preview_and_release_target_agree(self):
        w=self.window;dock=w.docks['variables'];header=dock.titleBarWidget();controller=w.dock_drag
        origin=header.mapToGlobal(QPoint(50,16));controller.begin(dock,header,origin)
        point=w.mapToGlobal(QPoint(w.centralWidget().geometry().center().x(),w.height()-75));controller.move(point)
        target=controller.drag['target'];self.assertIsNotNone(target);self.assertTrue(w.dock_preview.isVisible());controller.release(point)
        self.assertFalse(dock.isFloating());self.assertFalse(w.dock_preview.isVisible())
        if target[0]=='area':self.assertEqual(w.dockWidgetArea(dock),{'left':Qt.DockWidgetArea.LeftDockWidgetArea,'right':Qt.DockWidgetArea.RightDockWidgetArea,'top':Qt.DockWidgetArea.TopDockWidgetArea,'bottom':Qt.DockWidgetArea.BottomDockWidgetArea}[target[1]])
    def test_escape_cancels_dock_drag(self):
        w=self.window;dock=w.docks['variables'];area=w.dockWidgetArea(dock);header=dock.titleBarWidget();start=header.mapToGlobal(QPoint(45,15))
        w.dock_drag.begin(dock,header,start);w.dock_drag.move(start+QPoint(80,80));self.assertTrue(dock.isFloating());QTest.keyClick(header,Qt.Key.Key_Escape)
        self.assertIsNone(w.dock_drag.drag);self.assertFalse(dock.isFloating());self.assertEqual(w.dockWidgetArea(dock),area)
    def test_drop_outside_keeps_floating_panel(self):
        w=self.window;dock=w.docks['variables'];header=dock.titleBarWidget();start=header.mapToGlobal(QPoint(40,15));target=w.mapToGlobal(QPoint(-200,-200))
        w.dock_drag.begin(dock,header,start);w.dock_drag.move(target);w.dock_drag.release(target);self.assertTrue(dock.isFloating())
    def test_focus_layout_hides_panels_and_studio_restores(self):
        self.window.apply_layout('focus');self.assertTrue(all(d.isHidden() for d in self.window.docks.values()));self.window.apply_layout('studio');self.assertFalse(self.window.docks['console'].isHidden())
    def test_status_reports_actual_indent_and_crlf(self):
        e=self.window.add_document(Document(text='x=1',file=TextFile(newline='\r\n')));self.window.data['indent_width']=2;self.window.cursor_changed()
        self.assertIn('CRLF',self.window.cursor_label.text());self.assertIn('Отступ: 2',self.window.cursor_label.text())
    def test_stale_git_markers_do_not_apply(self):
        e=self.window.editor();e.set_git_markers({1:'added'});self.window.receive_git({'action':'gutter','identity':e.model.identity,'revision':e.revision-1,'markers':{1:'deleted'}})
        self.assertEqual(e.git_markers,{1:'added'})
    def test_current_git_markers_apply_without_text_mutation(self):
        e=self.window.editor();source=e.toPlainText();self.window.receive_git({'action':'gutter','identity':e.model.identity,'revision':e.revision,'markers':{1:'modified'}})
        self.assertEqual(e.git_markers,{1:'modified'});self.assertEqual(e.toPlainText(),source)
    def test_variables_filter_preserves_rows(self):
        self.window.variables.set_items([{'name':'team','value':'list','type':'list'},{'name':'answer','value':'42','type':'int'}]);self.window.variable_filter.setText('answer')
        tree=self.window.variables;self.assertTrue(tree.topLevelItem(0).isHidden());self.assertFalse(tree.topLevelItem(1).isHidden());self.assertEqual(tree.topLevelItemCount(),2)
    def test_empty_variables_state_disappears_after_namespace(self):
        tree=self.window.variables;tree.set_items([]);self.assertFalse(tree.empty.isHidden());tree.set_items([{'name':'x','value':'1','type':'int'}]);self.assertTrue(tree.empty.isHidden())
    def test_diff_highlight_does_not_mutate_text(self):
        text='@@ -1 +1 @@\n-old\n+new\n';self.window.diff.setPlainText(text);self.window.diff_highlighter.rehighlight();self.assertEqual(self.window.diff.toPlainText(),text)
        self.assertTrue(self.window.diff.document().findBlockByNumber(2).layout().formats())
    def test_button_accessible_label_tracks_action(self):
        button=Button('Обновить',motion=Motion(True));button.setText('Открыть ExpertIDLE');self.assertEqual(button.accessibleName(),'Открыть ExpertIDLE');button.deleteLater()
    def test_reduced_motion_stops_own_animations(self):
        self.window.editor().setFocus();self.window.run_button.set_busy(True);self.window.motion.set_reduced(True);QTest.qWait(40);self.assertEqual(len(self.window.motion.active),0)
    def updater(self):
        source=self.root/'payload';package(source,'0.3.0-qt.4');path=archive(source,self.root/'test.eidupdate')
        with patch.dict(os.environ,{'EXPERTIDLE_CONFIG_DIR':str(self.root/'update-profile')}):dialog=UpdateDialog(path,self.root/'install',Path(sys.executable))
        return self.keep(dialog)
    def test_update_dialog_is_real_qt_and_idle_until_confirmed(self):
        d=self.updater();d.show();QTest.qWait(60);self.assertIsNone(d.worker);self.assertFalse(d.started);self.assertEqual(d.target_version,'0.3.0-qt.4')
    def test_update_progress_animates_to_worker_value(self):
        d=self.updater();d.show();d.apply_status({'percent':78,'message':'Проверка компонентов','status':'working'});QTest.qWait(280);self.assertEqual(round(d.progress.progress),78)
    def test_update_failure_keeps_retry_available(self):
        d=self.updater();d.finish_error('Test failure');self.assertTrue(d.install_button.isEnabled());self.assertEqual(d.install_button.text(),'Повторить');self.assertTrue(d.progress.failed)
    def test_update_reading_package_does_not_activate_anything(self):
        d=self.updater();d.show();d.reject();self.assertFalse((self.root/'install/current.json').exists())
    def test_process_wait_detects_current_process(self):self.assertTrue(process_alive(os.getpid()));self.assertFalse(process_alive(0))

if __name__=='__main__':unittest.main()
