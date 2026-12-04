"""Real Qt model changes and filesystem stress, not generated interface mockups."""
from __future__ import annotations
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt, QCoreApplication, QEvent, QPersistentModelIndex, QPoint, QModelIndex
from PySide6.QtGui import QStandardItemModel, QStandardItem
from PySide6.QtWidgets import QApplication, QListWidget, QTreeView, QTabBar
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.qtui.window import Window
from expertidle.qtui.design import Button, apply_style
from expertidle.qtui.project_tree import ProjectTreeView, ProjectRowDelegate
from expertidle.qtui.interactions import ViewAccent
from expertidle.visual_settings import effects_for


class NavigationTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name)
        self.errors=[];self.previous=sys.excepthook
        sys.excepthook=lambda k,e,t:self.errors.append(k.__name__+': '+str(e))
        self.w=Window(Settings(self.base/'profile'),restore=False);self.w.show()
        self.extras=[];QTest.qWait(70)
        for e in self.w.editors():e.analysis_timer.stop()
        self.w.analysis.close();self.w.motion.quality='full';self.w.motion.economy=False
        self.w.window_transition.settle()
    def tearDown(self):
        for e in self.extras:
            if isValid(e):e.hide();e.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(30)
        sys.excepthook=self.previous;self.temp.cleanup();self.assertEqual(self.errors,[])
    def until(self,test,ms=3000):
        deadline=time.monotonic()+ms/1000
        while not test() and time.monotonic()<deadline:QTest.qWait(10)
        self.assertTrue(test())
    def click(self,key):
        QTest.mouseClick(self.w.activity_buttons[key],Qt.MouseButton.LeftButton)
        QTest.qWait(30);self.w.dock_navigation.sync()
    def exposed(self,key):return self.w.dock_navigation.exposed(key)
    def list_view(self):
        v=QListWidget(self.w);v.setGeometry(260,160,300,260)
        v.addItems(['b.py','c.py','d.py']);v.show();self.extras.append(v);self.w.action_motion.scan()
        QTest.qWait(10);a=self.w.action_motion.items[id(v)];v.setCurrentRow(1)
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()))
        return v,a
    def model_tree(self):
        tree=ProjectTreeView(self.w.motion,self.w);tree.setGeometry(260,170,320,320)
        model=QStandardItemModel(tree);model.appendRow(QStandardItem('folder'))
        model.item(0).appendRows([QStandardItem('file_%02d.py'%n) for n in range(12)])
        tree.setModel(model);tree.setHeaderHidden(True);tree.show();self.extras.append(tree)
        self.w.action_motion.scan();QTest.qWait(15);return tree,model
    def project(self,count=4):
        p=self.base/'project';p.mkdir()
        for n in range(count):(p/f'm_{n:04d}.py').write_text(f'value = {n}\n')
        self.w.set_project(p,save=False)
        self.until(lambda:self.w.file_model.rowCount(self.w.file_tree.rootIndex())==count)
        self.w.file_tree.row_motion.finish();return p
    def test_separate_variables_and_debug_controls(self):
        b=self.w.activity_buttons
        self.assertIn('variables',b);self.assertIn('debug',b)
        self.assertIsNot(b['variables'],b['debug']);self.assertEqual(b['variables'].glyph,'variables')
        self.assertEqual(b['debug'].glyph,'bug')
    def test_one_settings_gear_at_large_and_compact_sizes(self):
        for size in [(1500,960),(1000,700)]:
            self.w.resize(*size);QTest.qWait(25)
            gears=[b for b in self.w.findChildren(Button) if b.glyph=='settings']
            self.assertEqual(gears,[self.w.settings_button]);self.assertTrue(gears[0].isVisible())
    def test_debug_button_opens_debug_not_variables(self):
        self.w.show_dock('variables');QTest.qWait(20);self.click('debug')
        self.assertTrue(self.exposed('debug'));self.assertFalse(self.exposed('variables'))
        self.assertIsNone(self.w.debug);self.assertEqual(self.w.kernel.state,'offline')
    def test_variables_button_reaches_its_existing_tree(self):
        original=self.w.variables;self.w.show_dock('debug');QTest.qWait(20);self.click('variables')
        self.assertTrue(self.exposed('variables'));self.assertFalse(self.exposed('debug'))
        self.assertIs(self.w.variables,original)
    def test_inactive_tab_click_raises_instead_of_hiding_it(self):
        self.w.show_dock('debug');QTest.qWait(20)
        self.assertTrue(self.w.docks['variables'].isVisible())
        self.click('variables');self.assertTrue(self.exposed('variables'))
    def test_repeat_click_hides_only_current_pane(self):
        self.w.show_dock('variables');QTest.qWait(20);self.click('variables')
        self.assertTrue(self.w.docks['variables'].isHidden());self.assertFalse(self.w.activity_buttons['variables'].isChecked())
        self.click('variables');self.assertTrue(self.exposed('variables'))
    def test_sidebar_state_survives_editor_focus(self):
        self.w.show_dock('debug');QTest.qWait(20);self.w.editor().setFocus();QTest.qWait(20)
        self.assertTrue(self.w.activity_buttons['debug'].isChecked());self.assertFalse(self.w.activity_buttons['variables'].isChecked())
    def test_native_right_tabs_update_the_correct_buttons(self):
        for key in ('variables','debug','git','variables'):
            self.w.docks[key].raise_();QTest.qWait(20)
            self.assertTrue(self.w.activity_buttons[key].isChecked())
            self.assertEqual(sum(self.w.activity_buttons[k].isChecked() for k in ('variables','debug','git')),1)
    def test_search_is_not_a_sticky_dock_toggle(self):
        self.assertFalse(self.w.activity_buttons['search'].isCheckable())
    def test_settings_shortcut_still_exists_once(self):
        actions=[a for a in self.w.actions() if a.shortcut().toString()=='Ctrl+,']
        self.assertEqual(len(actions),1)
    def test_navigation_does_not_start_program_or_reset_draft(self):
        self.w.console.input.setPlainText('for i in range(3):\n    print(i)')
        draft=self.w.console.input.toPlainText();editor=self.w.editor();text=editor.toPlainText()
        for key in ('debug','variables')*5:self.click(key)
        self.assertIs(self.w.editor(),editor);self.assertEqual(editor.toPlainText(),text)
        self.assertEqual(self.w.console.input.toPlainText(),draft);self.assertIsNone(self.w.debug)
    def test_reopening_right_panel_starts_a_new_finite_transition(self):
        self.w.show_dock('debug');QTest.qWait(20);self.w.pane_motion.finish()
        started=self.w.pane_motion.started
        self.w.docks['debug'].hide();self.w.show_dock('debug');QTest.qWait(30)
        self.assertGreater(self.w.pane_motion.started,started)
    def test_hiding_right_panel_stops_its_transition(self):
        self.w.show_dock('debug');QTest.qWait(15);content=self.w.docks['debug'].widget()
        self.w.docks['debug'].hide();QTest.qWait(15)
        effect=content.graphicsEffect()
        self.assertNotIn((id(effect),b'progress'),self.w.motion.active)
    def test_navigation_timer_stops_in_idle(self):
        self.w.show_dock('variables');QTest.qWait(80);self.assertFalse(self.w.dock_navigation.timer.isActive())
    def test_insert_above_selected_row_rebases_by_identity(self):
        v,a=self.list_view();identity=QPersistentModelIndex(v.currentIndex());v.insertItem(0,'a.py')
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()))
        self.assertEqual(v.currentIndex(),QModelIndex(identity));self.assertEqual(v.currentItem().text(),'c.py')
    def test_remove_above_selection_keeps_visible_identity(self):
        v,a=self.list_view();v.takeItem(0)
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()));self.assertEqual(v.currentItem().text(),'c.py')
    def test_rename_sort_mid_transition_has_no_old_row(self):
        v,a=self.list_view();v.setCurrentRow(2);v.item(2).setText('a.py');v.sortItems()
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()));self.assertEqual(v.currentItem().text(),'a.py')
    def test_reset_erases_pulse_and_pending_geometry(self):
        v,a=self.list_view();v.insertItem(0,'a.py');v.clear();QTest.qWait(50)
        self.assertTrue(a.selection.isEmpty());self.assertEqual(a.amount,0);self.assertEqual(a.change,0)
        self.assertFalse(a.geometry_timer.isActive())
    def test_scroll_during_selection_move_does_not_return_to_old_coordinates(self):
        v,a=self.list_view();v.addItems([str(n) for n in range(100)]);QTest.qWait(30)
        v.setCurrentRow(5);v.verticalScrollBar().setValue(3);QTest.qWait(350)
        self.assertEqual(a.selection,a.row_rect(v.currentIndex()));self.assertEqual(a.hoverAmount,0)
    def test_overlay_origin_survives_real_scroll_and_direct_viewport_scroll(self):
        v,a=self.list_view();v.addItems([str(n) for n in range(160)])
        v.setCurrentRow(90);v.scrollTo(v.currentIndex());QTest.qWait(300)
        self.assertEqual(a.geometry(),v.viewport().rect())
        for delta in (-35,70,-70):
            v.viewport().scroll(0,delta)
            self.assertEqual(a.pos(),QPoint(0,0))
    def test_large_list_selection_global_coordinates_match_pixels(self):
        v,a=self.list_view();v.addItems([str(n) for n in range(160)])
        for row in (60,2,120,8):
            v.setCurrentRow(row);v.scrollTo(v.currentIndex());QTest.qWait(230)
            self.assertEqual(a.mapToGlobal(QPoint(0,0)),v.viewport().mapToGlobal(QPoint(0,0)))
            self.assertEqual(a.selection,a.row_rect(v.currentIndex()))
    def test_editor_accents_do_not_scroll_away_with_code(self):
        from expertidle.qtui.interactions import feedback
        e=self.w.editor();e.setPlainText('\n'.join('value = '+str(n) for n in range(200)))
        e.analysis_timer.stop();e.go_to(130);feedback(e,'jump');QTest.qWait(30)
        e.verticalScrollBar().setValue(20);QTest.qWait(15)
        self.assertEqual(e.action_accent.pos(),QPoint(0,0))
        for item in e.viewport().children():
            from expertidle.qtui.viewport_overlay import ViewportOverlay
            if isinstance(item,ViewportOverlay):self.assertEqual(item.pos(),QPoint(0,0))
    def test_viewport_resize_rebases_and_clips_selection(self):
        v,a=self.list_view();v.resize(175,110);QTest.qWait(250)
        self.assertEqual(a.geometry(),v.viewport().rect());self.assertEqual(a.selection,a.row_rect(v.currentIndex()))
    def test_model_change_rebinds_without_old_callbacks(self):
        tree,model=self.model_tree();a=self.w.action_motion.items[id(tree)]
        other=QStandardItemModel(tree);other.appendRow(QStandardItem('other.py'));tree.setModel(other)
        self.w.action_motion.scan();self.assertIs(a.bound_model,other)
        tree.setCurrentIndex(other.index(0,0));QTest.qWait(250)
        old=a.selection;model.appendRow(QStandardItem('unrelated.py'));QTest.qWait(30);self.assertEqual(a.selection,old)
    def test_hide_cancels_pending_rebase_and_pulses(self):
        v,a=self.list_view();v.insertItem(0,'a.py');v.hide();QTest.qWait(50)
        self.assertEqual(a.amount,0);self.assertFalse(a.geometry_timer.isActive())
        self.assertFalse([k for k in self.w.motion.active if k[0]==id(a)])
    def test_tree_uses_live_delegate_not_native_subtree_cache(self):
        self.assertIsInstance(self.w.file_tree,ProjectTreeView)
        self.assertIsInstance(self.w.file_tree.itemDelegate(),ProjectRowDelegate)
        self.w.file_tree.setAnimated(True);self.assertFalse(self.w.file_tree.isAnimated())
    def test_branch_reveal_has_intermediate_and_final_states(self):
        tree,model=self.model_tree();tree.expand(model.index(0,0))
        self.until(lambda:(id(tree.row_motion),b'progress') in self.w.motion.active)
        a=self.w.motion.active[(id(tree.row_motion),b'progress')];a.pause();a.setCurrentTime(a.duration()//2)
        self.assertGreater(tree.row_motion.progress,0);self.assertLess(tree.row_motion.progress,1)
        self.assertTrue(tree.row_motion.rows);tree.grab();a.resume()
        self.until(lambda:not tree.row_motion.rows)
    def test_new_project_tree_effect_is_independently_switchable(self):
        tree,model=self.model_tree();effects=effects_for(self.w.data);effects['project_tree']['enabled']=False
        self.w.apply_preferences({'animation_effects':effects});tree.expand(model.index(0,0));QTest.qWait(50)
        self.assertFalse(tree.row_motion.rows);self.assertTrue(self.w.motion.enabled('buttons'))
    def test_reduced_motion_keeps_real_children_without_decoration(self):
        tree,model=self.model_tree();self.w.apply_preferences({'reduced_motion':True});tree.expand(model.index(0,0));QTest.qWait(50)
        self.assertTrue(tree.isExpanded(model.index(0,0)));self.assertFalse(tree.row_motion.rows)
    def test_zero_intensity_never_leaves_row_highlights(self):
        v,a=self.list_view();self.w.apply_preferences({'motion_intensity':0});v.setCurrentRow(2);QTest.qWait(30)
        self.assertEqual(a.amount,0);self.assertEqual(a.change,0)
    def test_huge_batch_bypasses_animation_and_limits_storage(self):
        tree,model=self.model_tree();root=model.item(0);tree.expand(root.index());QTest.qWait(50)
        root.appendRows([QStandardItem(f'new_{n:04d}.py') for n in range(1200)]);QTest.qWait(100)
        self.assertEqual(root.rowCount(),1212);self.assertLessEqual(len(tree.row_motion.rows),64)
        self.assertGreater(tree.row_motion.suppressed,0);self.assertFalse(tree.row_motion.timer.isActive())
    def test_deleting_revealing_branch_clears_persistent_references(self):
        tree,model=self.model_tree();tree.expand(model.index(0,0));QTest.qWait(30);model.clear();QTest.qWait(80)
        self.assertFalse(tree.row_motion.rows);self.assertFalse(tree.row_motion.timer.isActive())
    def test_root_switch_clears_pending_row_feedback(self):
        tree,model=self.model_tree();tree.expand(model.index(0,0));QTest.qWait(30)
        tree.setRootIndex(model.index(0,0));QTest.qWait(80)
        self.assertFalse(tree.row_motion.rows);self.assertFalse(tree.row_motion.timer.isActive())
    def test_real_files_insert_sort_remove_preserves_selection(self):
        p=self.project();v=self.w.file_tree;m=self.w.file_model;a=self.w.action_motion.items[id(v)]
        idx=m.index(str(p/'m_0002.py'));v.setCurrentIndex(idx);QTest.qWait(220)
        for n in range(100):(p/f'a_{n:04d}.py').write_text('x=1\n')
        self.until(lambda:m.rowCount(v.rootIndex())==104,8000)
        v.scrollTo(v.currentIndex());QTest.qWait(60)
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()))
        self.assertEqual(m.fileName(v.currentIndex()),'m_0002.py')
        for n in range(100):(p/f'a_{n:04d}.py').unlink()
        self.until(lambda:m.rowCount(v.rootIndex())==4,8000)
        self.until(lambda:a.selection==a.row_rect(v.currentIndex()))
        self.assertEqual(m.fileName(v.currentIndex()),'m_0002.py')
    def test_project_tree_rejects_external_symlink(self):
        p=self.project();outside=self.base/'outside.py';outside.write_text('external = True\n')
        link=p/'linked.py'
        try:link.symlink_to(outside)
        except (NotImplementedError,OSError):self.skipTest('symbolic links are unavailable')
        self.until(lambda:self.w.file_model.index(str(link)).isValid())
        index=self.w.file_model.index(str(link))
        before={e.model.file.path for e in self.w.editors()}
        self.w.file_tree.doubleClicked.emit(index)
        self.assertEqual({e.model.file.path for e in self.w.editors()},before)
        self.assertNotIn(outside.resolve(),before);self.assertIn('за пределами проекта',self.w._last_error)
    def test_project_tree_opens_regular_file(self):
        p=self.project();path=p/'ordinary.py';path.write_text('ordinary = True\n')
        self.until(lambda:self.w.file_model.index(str(path)).isValid())
        index=self.w.file_model.index(str(path))
        self.w.file_tree.doubleClicked.emit(index)
        self.until(lambda:self.w.editor().model.file.path==path.resolve())
    def test_unrestricted_opener_still_opens_external_file(self):
        self.project();outside=self.base/'outside.py';outside.write_text('external = True\n')
        editor=self.w.open_path(outside)
        self.assertIsNotNone(editor);self.assertEqual(editor.model.file.path,outside.resolve())
    def test_large_directory_stays_interactive_with_real_model(self):
        p=self.project(600);v=self.w.file_tree;m=self.w.file_model
        idx=m.index(str(p/'m_0500.py'));v.setCurrentIndex(idx);v.scrollTo(idx);QTest.qWait(60)
        self.assertEqual(m.fileName(v.currentIndex()),'m_0500.py')
        QTest.keyClick(v,Qt.Key.Key_Down);self.assertNotEqual(v.currentIndex(),idx)
        self.assertLessEqual(len(v.row_motion.rows),64);self.assertFalse(v.isAnimated())
    def test_navigation_and_tree_cleanup_have_no_idle_timer(self):
        p=self.project(12);v=self.w.file_tree;QTest.qWait(700)
        self.assertFalse(v.row_motion.timer.isActive());self.assertFalse(v.row_motion.rows)
        self.assertFalse(self.w.action_motion.items[id(v)].geometry_timer.isActive())
        self.w.dock_navigation.dispose();self.assertFalse(self.w.dock_navigation.timer.isActive())
    def test_redock_after_file_growth_never_creates_second_tree(self):
        self.project(70);d=self.w.docks['project'];v=self.w.file_tree
        for _ in range(4):d.setFloating(True);QTest.qWait(5);d.setFloating(False);QTest.qWait(5)
        self.assertIs(self.w.file_tree,v);self.assertEqual(len(d.findChildren(ProjectTreeView)),1)
        self.assertIsNone(d.graphicsEffect());self.assertFalse(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))

if __name__=='__main__':unittest.main()
