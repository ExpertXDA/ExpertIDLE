"""Actual Qt recording/replay flows. No Computer Use or user profile changes."""
import sys
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer,QEventLoop,Qt,QCoreApplication,QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication,QPlainTextEdit,QFileDialog,QMessageBox
from expertidle.documents import Document
from expertidle.storage import Settings
from expertidle.qtui.window import Window
from expertidle.qtui.design import Button


class TraceHistoryGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE trace Qt тест ');self.root=Path(self.temp.name)
        self.errors=[];self.oldhook=sys.excepthook;sys.excepthook=lambda kind,error,tb:self.errors.append(str(error))
        self.window=Window(Settings(self.root/'profile'),restore=False,start_kernel=False);self.window.resize(1460,960);self.window.show()
        self.window.interpreter=sys.executable;self.wait(.03)
    def tearDown(self):
        try:
            self.window.shutdown();self.window.hide();self.window.deleteLater();self.wait(.05)
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.oldhook;self.temp.cleanup()
    def wait(self,seconds):
        loop=QEventLoop();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec()
    def until(self,predicate,seconds=20):
        if predicate():return
        loop=QEventLoop();timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:loop.quit() if predicate() else None)
        timer.start();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec();timer.stop()
        self.assertTrue(predicate(),'Qt trace condition not reached; '+str(self.errors))
    def file(self,source):
        path=self.root/'program.py';path.write_text('disk_original=1\n',encoding='utf-8')
        model=Document.load(path);model.text=source
        return self.window.add_document(model)
    def record(self,source):
        editor=self.file(source);self.window.record_execution();controller=self.window._trace_history
        self.assertIsNotNone(controller.dialog);self.assertFalse(controller.running)
        next(b for b in controller.dialog.findChildren(Button) if b.text()=='Выполнить с записью').click()
        self.until(lambda:controller.model.count>0 and not controller.running)
        self.until(lambda:controller.view is not None)
        return editor,controller

    def test_no_history_widget_thread_or_process_before_explicit_action(self):
        self.assertIsNone(self.window._trace_history);self.assertNotIn('trace',self.window.docks)
        self.window.show_execution_history();c=self.window._trace_history
        self.assertFalse(c.service.stats()['thread']);self.assertFalse(c.running);self.assertEqual(c.model.rowCount(),0)
        self.assertIsNone(self.window.kernel.process)

    def test_trace_metadata_labels_render_markup_as_plain_text(self):
        self.window.show_execution_history();c=self.window._trace_history
        event={'path':'safe.py','line':7,'function':'','event':'line','thread_id':1,'frame_id':1,'locals':{'values':{}}}
        for function in ('<img src="https://example.invalid/spoof"><b>spoof</b>','<module>'):
            event['function']=function;c.present({'index':0,'event':event,'stack':[]})
            self.assertEqual(c.panel.story_where.textFormat(),Qt.TextFormat.PlainText)
            self.assertEqual(c.panel.position.textFormat(),Qt.TextFormat.PlainText)
            self.assertEqual(c.panel.story_where.text(),f'{function}() · строка 7 · safe.py')
            self.assertIn(function,c.panel.position.text())

    def test_launch_is_explicit_and_unsaved_buffer_keeps_disk_cursor_and_undo(self):
        sentinel=self.root/'executed'
        editor=self.file('open('+repr(str(sentinel))+',"w").write("yes")\nx=3\nprint(x)\n')
        cursor=editor.textCursor();cursor.setPosition(5);editor.setTextCursor(cursor);before=editor.toPlainText();revision=editor.revision
        self.window.record_execution();c=self.window._trace_history;self.wait(.1);self.assertFalse(sentinel.exists())
        next(b for b in c.dialog.findChildren(Button) if b.text()=='Выполнить с записью').click()
        self.until(lambda:sentinel.exists() and not c.running);self.until(lambda:c.view is not None)
        self.assertEqual(editor.toPlainText(),before);self.assertEqual(editor.revision,revision);self.assertEqual(editor.textCursor().position(),5)
        self.assertEqual((self.root/'program.py').read_text(),'disk_original=1\n');self.assertIsNone(self.window.kernel.process)

    def test_history_step_stack_and_readonly_snapshot_never_execute_again(self):
        sentinel=self.root/'once';editor,c=self.record('open('+repr(str(sentinel))+',"w").write("first")\ndef f(v):\n result=v*2\n return result\nx=f(4)\n')
        sentinel.write_text('unchanged');c.panel.select(0);self.until(lambda:c.view['index']==0)
        c.panel.select(c.model.count-1);self.until(lambda:c.view['index']==c.model.count-1)
        c.source();self.until(lambda:c.snapshot_dialog is not None)
        edit=c.snapshot_dialog.findChild(QPlainTextEdit);self.assertTrue(edit.isReadOnly());self.assertEqual(edit.toPlainText(),editor.toPlainText())
        self.assertEqual(sentinel.read_text(),'unchanged')

    def test_edit_marks_stale_removes_trace_highlight_and_keeps_saved_source(self):
        editor,c=self.record('x=1\nx=2\n');c.panel.select(2);self.until(lambda:c.view['index']==2)
        editor.insertPlainText('# changed\n');self.assertIsNone(editor._trace_line)
        self.assertIn('Исходник изменён',c.panel.notice.text());self.assertNotEqual(editor.revision,c.context['revision'])
        c.source();self.until(lambda:c.snapshot_dialog is not None)
        self.assertEqual(c.snapshot_dialog.findChild(QPlainTextEdit).toPlainText(),'x=1\nx=2\n')

    def test_rapid_scrub_is_latest_wins_and_pages_stay_bounded(self):
        editor,c=self.record('for i in range(300):\n x=i\n')
        for index in range(100):c.panel.select(index)
        self.until(lambda:c.view['index']==99)
        for start in range(0,c.model.count,64):
            c.model.data(c.model.index(start,1));self.wait(.01)
        self.until(lambda:not c.model.pending)
        self.assertLessEqual(len(c.model.pages),4);self.assertLessEqual(c.service.stats()['pending'],16)

    def test_cancel_releases_worker_and_dap_cannot_start_while_recording(self):
        editor=self.file('import time\nfor i in range(30):\n x=i\ntime.sleep(60)\n')
        self.window.record_execution();c=self.window._trace_history;c.dialog.run();self.until(lambda:c.model.count>=32)
        with patch.object(self.window,'error') as error:self.window.start_debug();self.assertTrue(error.called)
        self.assertIsNone(self.window.debug);c.cancel();self.until(lambda:not c.running)
        self.assertIn('неполная',c.panel.notice.text());self.assertEqual(c.service.stats()['worker']['active'],0)

    def test_hidden_history_stops_autoplay_and_close_origin_cleans_history(self):
        editor,c=self.record('x=1\nx=2\n');c.panel.select(0);c.panel.toggle_play();self.assertTrue(c.panel.timer.isActive())
        c.dock.hide();self.wait(.03);self.assertFalse(c.panel.timer.isActive())
        editor.model.saved_text=editor.model.text;self.window.close_tab(self.window.tabs.indexOf(editor));self.wait(.05)
        self.assertEqual(c.model.count,0);self.assertIsNone(c.run_id);self.assertIsNone(c.last)

    def test_clear_active_trace_keeps_execution_guard_until_owned_process_has_exited(self):
        editor=self.file('import time\nfor i in range(30):\n x=i\ntime.sleep(60)\n')
        self.window.record_execution();c=self.window._trace_history;c.dialog.run();self.until(lambda:c.model.count>=32)
        c.clear();self.assertTrue(c.running)
        with patch.object(self.window,'error') as error:self.window.run_file();self.assertTrue(error.called)
        self.until(lambda:not c.running);self.assertEqual(c.service.stats()['worker']['active'],0)

    def test_explicit_gui_export_import_and_preview_never_repeat_side_effect(self):
        sentinel=self.root/'once';editor,c=self.record('open('+repr(str(sentinel))+',"w").write("first")\nx=3\n')
        archive=self.root/'history.eidtrace'
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Save),patch.object(QFileDialog,'getSaveFileName',return_value=(str(archive),'')):
            c.export_file()
        self.until(lambda:'экспортирована' in c.panel.notice.text())
        sentinel.write_text('unchanged')
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(archive),'')):c.import_file()
        self.until(lambda:'Открыта сохранённая' in c.panel.notice.text())
        self.until(lambda:c.view is not None);c.source();self.until(lambda:c.snapshot_dialog is not None)
        self.assertEqual(sentinel.read_text(),'unchanged');self.assertTrue(c.snapshot_dialog.findChild(QPlainTextEdit).isReadOnly())

    def test_virtual_table_can_expose_million_rows_without_million_widgets(self):
        self.window.show_execution_history();c=self.window._trace_history
        before=len(c.panel.findChildren(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget))
        c.model.grow(1000000);self.assertEqual(c.model.rowCount(),1000000)
        self.assertEqual(len(c.panel.findChildren(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget)),before)
        self.assertLessEqual(len(c.model.pages),4);self.assertFalse(c.service.stats()['thread'])

    def test_million_loop_stops_at_25k_events_and_viewer_remains_responsive(self):
        editor=self.file('for i in range(1000000):\n x=i\nprint(x)\n');ticks=[];timer=QTimer();timer.setInterval(20);timer.timeout.connect(lambda:ticks.append(time.perf_counter()));timer.start()
        self.window.record_execution();c=self.window._trace_history;c.dialog.run();self.until(lambda:not c.running,seconds=30);timer.stop()
        self.assertEqual(c.model.count,25000);self.assertTrue(c.summary['partial_trace']);self.assertEqual(c.summary['reason'],'events')
        # The bounded recorder can finish in roughly 200 ms on a fast machine;
        # five delivered 20 ms heartbeats already proves that the nested event
        # loop stayed live.  Requiring an eleventh tick made faster completion
        # fail even though the UI had continued processing events throughout.
        self.assertGreaterEqual(len(ticks),5)
        if len(ticks)>1:self.assertLess(max(b-a for a,b in zip(ticks,ticks[1:])),1.)
        c.panel.select(c.model.count-1);self.until(lambda:c.view is not None and c.view['index']==24999)
        self.assertLessEqual(len(c.model.pages),4);self.assertEqual(c.view['event']['index'],24999)

    def test_syntax_error_without_events_can_open_exact_readonly_snapshot(self):
        editor=self.file('if :\n');self.window.record_execution();c=self.window._trace_history;c.dialog.run()
        self.until(lambda:not c.running and 'Ошибка выполнения' in c.panel.notice.text())
        self.assertEqual(c.model.count,0);c.source();self.until(lambda:c.snapshot_dialog is not None)
        edit=c.snapshot_dialog.findChild(QPlainTextEdit);self.assertTrue(edit.isReadOnly());self.assertEqual(edit.toPlainText(),'if :\n')

    def test_new_run_clears_old_values_highlight_and_snapshot_before_result(self):
        editor,c=self.record('x=1\nx=2\n');c.source();self.until(lambda:c.snapshot_dialog is not None)
        self.assertGreater(c.panel.values.topLevelItemCount(),0)
        self.window.record_execution();c.dialog.run()
        self.assertEqual(c.panel.values.topLevelItemCount(),0);self.assertIsNone(c.snapshot_dialog);self.assertIsNone(editor._trace_line)
        self.until(lambda:not c.running and c.model.count>0)

    def test_preferences_during_recording_preserve_execution_indicator_and_snapshot(self):
        editor=self.file('import time\nfor i in range(30):\n x=i\ntime.sleep(60)\n')
        self.window.record_execution();c=self.window._trace_history;c.dialog.run();self.until(lambda:c.model.count>=32)
        before=editor.toPlainText();self.window.apply_preferences({'reduced_motion':True,'motion_quality':'economy'})
        self.assertTrue(self.window.run_button._busy);self.assertTrue(c.running);self.assertEqual(editor.toPlainText(),before)
        c.cancel();self.until(lambda:not c.running)

    def test_history_remains_usable_in_compact_window_without_forcing_large_height(self):
        self.window.resize(1000,700);editor,c=self.record('x=1\nx=2\n')
        self.assertLessEqual(self.window.height(),720)
        self.assertTrue(c.panel.story.isVisible());self.assertFalse(c.panel.advanced.isVisible())
        self.assertLessEqual(c.panel.width(),self.window.width());c.panel.toggle_details();QCoreApplication.processEvents()
        self.assertGreater(c.panel.values.viewport().height(),60);self.assertTrue(c.panel.stack.isVisible())

    def test_actual_recorded_hotspots_reach_minimap_and_edit_invalidates_them(self):
        from expertidle.minimap_index import LAYERS
        # This scenario verifies the visible MiniMap producer.  The workbench
        # deliberately suspends a map that is hidden by the compact-width rule.
        self.window.resize(2000,1000);self.wait(.03)
        editor,c=self.record('for i in range(3):\n x=i\n')
        self.until(lambda:getattr(editor,'trace_hotspots',{})=={1:4,2:3})
        state=editor.minimap.overview
        def total():
            if state.counts is None:return -1
            start=LAYERS.index('trace')*state.bins;return sum(state.counts[start:start+state.bins])
        self.until(lambda:total()==7)
        editor.insertPlainText('# edited\n');self.until(lambda:total()==0)

    def test_live_insights_badges_are_bounded_recorded_clickable_and_stale_on_edit(self):
        editor,c=self.record('x=5*10\nfor i in range(3):\n x=i\n')
        self.until(lambda:len(editor.insight_badges)>=2)
        self.assertEqual(editor.insight_run_id,c.run_id);self.assertIn('x = 2',editor.insight_badges[3]['text'])
        self.assertEqual(editor.insight_badges[3]['count'],3);self.assertLessEqual(len(editor.insight_badges),250)
        cursor=editor.textCursor().position();revision=editor.revision;editor.viewport().repaint();self.assertTrue(editor._insight_hitboxes)
        index=editor.insight_badges[1]['event_index'];editor.insightActivated.emit(index)
        self.until(lambda:c.view is not None and c.view['index']==index)
        self.assertEqual(editor.textCursor().position(),cursor);self.assertEqual(editor.revision,revision)
        editor.insertPlainText('# stale\n');self.assertFalse(editor.insight_badges);self.assertIsNone(editor.insight_run_id)

    def test_tabified_console_activation_stops_hidden_history_playback(self):
        editor,c=self.record('for i in range(100):\n x=i\n');c.panel.select(0);c.panel.toggle_play()
        self.assertTrue(c.panel.timer.isActive());self.window.docks['console'].raise_()
        self.until(lambda:c.dock.visibleRegion().isEmpty());self.assertFalse(c.panel.timer.isActive())
        c.show();self.wait(.03);self.assertFalse(c.panel.timer.isActive())


if __name__=='__main__':unittest.main()
