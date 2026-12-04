"""Real Qt overview scrolling, cached painting, layers and worker cleanup."""
from pathlib import Path
import os,subprocess,sys,tempfile,time,traceback,unittest
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint,QCoreApplication,QEvent,QEventLoop,QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication,QPlainTextEdit,QToolTip
from PySide6.QtTest import QTest
from expertidle.qtui.editor import Editor,DocumentLines
from expertidle.qtui.design import apply_style,Motion
from expertidle.documents import Document
from expertidle.minimap_index import LAYERS


class OverviewGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.widgets=[];self.errors=[];self.old_hook=sys.excepthook
        sys.excepthook=lambda kind,value,tb:self.errors.append(''.join(traceback.format_exception(kind,value,tb)))
    def tearDown(self):
        for editor in self.widgets:editor.minimap.dispose();editor.analysis_timer.stop();editor.hide();editor.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(20)
        sys.excepthook=self.old_hook;self.assertEqual(self.errors,[])
    def editor(self,source,**settings):
        motion=Motion();motion.set_reduced(True)
        editor=Editor(Document(text=source),{'font_size':13,'minimap':True,**settings},motion)
        self.widgets.append(editor);editor.resize(1100,760);editor.show();editor.activateWindow();editor.analysis_timer.stop();return editor
    def until(self,predicate,seconds=10):
        end=time.monotonic()+seconds;loop=QEventLoop();timer=QTimer();timer.setInterval(15)
        timer.timeout.connect(lambda:loop.quit() if predicate() or time.monotonic()>=end else None)
        if not predicate():timer.start();loop.exec();timer.stop()
        self.assertTrue(predicate(),self.errors)
    def ready(self,editor):
        state=editor.minimap.overview
        self.until(lambda:state.code is not None and state.counts is not None and state.current is None and not state.timer.isActive())
        self.assertEqual(state.error,'');return state
    def total(self,state,kind):
        i=LAYERS.index(kind);return sum(state.counts[i*state.bins:(i+1)*state.bins])
    def test_small_default_document_needs_no_worker_or_periodic_timer(self):
        editor=self.editor('def hello():\n    print("Привет 🐍")\n');state=self.ready(editor)
        self.assertIsNone(state.manager);self.assertFalse(state.timer.isActive());self.assertFalse(state.hover_timer.isActive())
        self.assertIsNotNone(state.image);self.assertIsInstance(editor._mini_lines,DocumentLines)
        self.assertEqual(editor._mini_lines[1],'    print("Привет 🐍")')
    def test_full_100k_document_bottom_click_scrolls_without_moving_caret_selection_or_undo(self):
        source='value=1\n'*99999+'# document end';editor=self.editor(source);state=self.ready(editor)
        cursor=editor.textCursor();cursor.setPosition(1);cursor.setPosition(5,QTextCursor.MoveMode.KeepAnchor);editor.setTextCursor(cursor)
        before=(editor.textCursor().position(),editor.textCursor().anchor(),editor.model.cursor,editor.revision,editor.document().isUndoAvailable())
        QTest.mouseClick(editor.minimap,Qt.MouseButton.LeftButton,pos=QPoint(40,editor.minimap.height()-5));QTest.qWait(20)
        self.assertGreater(editor.firstVisibleBlock().blockNumber(),99900)
        self.assertEqual((editor.textCursor().position(),editor.textCursor().anchor(),editor.model.cursor,editor.revision,editor.document().isUndoAvailable()),before)
        self.assertEqual(editor.toPlainText(),source);self.assertLessEqual(state.bins,4096)
    def test_drag_to_middle_and_top_preserves_selection(self):
        editor=self.editor('value=1\n'*9999+'# end');self.ready(editor);editor.selectAll();before=editor.textCursor().selectedText()
        widget=editor.minimap
        QTest.mousePress(widget,Qt.MouseButton.LeftButton,pos=QPoint(40,widget.height()//2))
        QTest.mouseMove(widget,QPoint(40,7));QTest.mouseRelease(widget,Qt.MouseButton.LeftButton,pos=QPoint(40,7));QTest.qWait(20)
        self.assertLess(editor.firstVisibleBlock().blockNumber(),5);self.assertEqual(editor.textCursor().selectedText(),before)
    def test_wrapped_document_uses_visual_scroll_lines_without_text_caret_change(self):
        editor=self.editor(('value='+repr('a'*240)+'\n')*500,wrap=True);self.ready(editor)
        before=editor.textCursor().position();editor.minimap.move_to(editor.minimap.height()/2);QTest.qWait(30)
        first=editor.firstVisibleBlock().blockNumber();self.assertTrue(235<=first<=255,first)
        self.assertEqual(editor.textCursor().position(),before)
    def test_repeated_paint_uses_ready_image_and_does_not_rescan_source_or_launch_jobs(self):
        editor=self.editor('value=1\n'*9999+'# end');state=self.ready(editor);image=state.image.cacheKey()
        with patch.object(state,'events',side_effect=AssertionError('paint rescanned events')),patch.object(state,'rebuild',side_effect=AssertionError('paint reindexed')):
            for _ in range(12):editor.minimap.grab()
        self.assertEqual(state.image.cacheKey(),image);self.assertEqual(state.manager.stats()['threads'],0)
    def test_independent_layers_keep_collisions_and_toggling_does_not_start_analysis(self):
        editor=self.editor('value=1\n'*1999+'# end');state=self.ready(editor)
        editor.set_analysis({'revision':editor.revision,'items':[{'line':1500,'column':0,'end_column':2,'severity':'error','message':'error','code':'E001'},
                                                                  {'line':1500,'column':2,'end_column':4,'severity':'warning','message':'warn','code':'W101'}],'spans':[]})
        editor.breakpoints={1500:{}};editor.anchor_breakpoints();editor.execution_line=1500;editor.update_selections()
        editor.set_git_markers({1500:'modified'});editor.bookmarks={1500};editor.trace_revision=editor.revision;editor.trace_hotspots={1500:17};state.markers_changed()
        self.ready(editor)
        for kind in ('error','warning','breakpoint','debug','git_modified','bookmark'):self.assertEqual(self.total(state,kind),1)
        self.assertEqual(self.total(state,'trace'),17);before=state.counts.tobytes();image=state.image.cacheKey()
        with patch.object(state,'rebuild',side_effect=AssertionError('layer visibility launched analysis')):
            state.set_layer('diagnostics',False);state.set_layer('git',False)
        self.assertEqual(state.counts.tobytes(),before);self.assertNotEqual(state.image.cacheKey(),image)
        self.assertFalse(state.layer('diagnostics'));self.assertTrue(state.layer('breakpoints'));self.assertFalse(state.timer.isActive())
    def test_more_than_1000_search_results_are_indexed(self):
        editor=self.editor('value=1\n'*2999+'# end');self.ready(editor)
        editor.set_search_ranges([(i*8,i*8+5) for i in range(2000)]);state=self.ready(editor)
        self.assertEqual(len(editor._search_ranges),1000);self.assertEqual(len(editor._map_search_ranges),2000)
        self.assertEqual(self.total(state,'search'),2000)
    def test_10000_diagnostics_use_all_markers_but_only_visible_underlines(self):
        from PySide6.QtGui import QTextCharFormat
        editor=self.editor('value=1\n'*9999+'# end');state=self.ready(editor)
        items=[{'line':i,'column':0,'end_column':2,'severity':'error' if i%2 else 'warning','code':'W101','message':'fixture'} for i in range(1,10001)]
        editor.set_analysis({'revision':editor.revision,'items':items,'spans':[]});self.ready(editor)
        self.assertEqual(self.total(state,'error'),5000);self.assertEqual(self.total(state,'warning'),5000)
        waves=lambda:[s for s in editor.extraSelections() if s.format.underlineStyle()==QTextCharFormat.UnderlineStyle.WaveUnderline]
        self.assertTrue(1<=len(waves())<=100);editor.minimap.move_to(editor.minimap.height()*.9);QTest.qWait(30)
        self.assertTrue(waves());self.assertTrue(all(s.cursor.blockNumber()>8000 for s in waves()))
        self.assertEqual(len(editor.diagnostics),10000)
    def test_marker_updates_reuse_code_without_copying_full_source(self):
        from expertidle.minimap_source import SourceBuffer
        editor=self.editor('value=1\n'*9999+'# end');state=self.ready(editor);code=state.code
        with patch('expertidle.minimap_source.SourceBuffer',wraps=SourceBuffer) as constructor:
            editor.set_git_markers({100:'added'});self.ready(editor)
        self.assertEqual(constructor.call_args.args[0],'');self.assertIs(state.code,code)
    def test_source_edit_removes_old_diagnostics_search_git_and_trace_markers(self):
        editor=self.editor('value=1\n'*1999+'# end');state=self.ready(editor)
        editor.set_analysis({'revision':editor.revision,'items':[{'line':1,'column':0,'end_column':1,'severity':'error','message':'old','code':'E001'}],'spans':[]})
        editor.set_git_markers({1:'modified'});editor.set_search_ranges([(0,1)]);editor.trace_revision=editor.revision;editor.trace_hotspots={1:20};state.markers_changed();self.ready(editor)
        editor.insertPlainText('# changed\n');self.assertIsNone(state.counts);self.ready(editor)
        for kind in ('error','search','git_modified','trace'):self.assertEqual(self.total(state,kind),0)
    def test_disabled_or_hidden_overview_releases_cache_jobs_and_timers(self):
        editor=self.editor('value=1\n'*1999+'# end');state=self.ready(editor);editor.settings['minimap']=False;editor.minimap.hide()
        self.assertIsNone(state.code);self.assertIsNone(state.counts);self.assertIsNone(state.image);self.assertFalse(state.timer.isActive())
        self.assertFalse(state.hover_timer.isActive());editor.insertPlainText('# edit\n');QTest.qWait(200)
        self.assertEqual(state.manager.stats()['threads'],0);self.assertEqual(state.jobs,{})
    def test_cancel_during_indexing_discards_late_result_and_closes_shared_mapping(self):
        from multiprocessing.shared_memory import SharedMemory
        editor=self.editor('value=1\n'*99999+'# end');state=editor.minimap.overview
        state.timer.stop();state.rebuild();name=next(iter(state.jobs.values()))[0].description['name'];editor.minimap.hide()
        self.until(lambda:state.manager.stats()['threads']==0);self.assertIsNone(state.code);self.assertEqual(state.jobs,{})
        with self.assertRaises(FileNotFoundError):SharedMemory(name=name)
    def test_project_change_invalidates_running_index(self):
        editor=self.editor('value=1\n'*1999+'# end');state=editor.minimap.overview
        state.timer.stop();state.rebuild();old=state.current;state.set_project('new-project')
        self.assertNotIn(old,state.jobs);self.ready(editor);self.assertEqual(state.project_id,'new-project')
        self.assertEqual(state.lines,editor.document().blockCount())
    def test_keyboard_scrolling_and_escape_leave_caret_untouched(self):
        editor=self.editor('value=1\n'*1999+'# end');self.ready(editor);before=editor.textCursor().position()
        editor.minimap.setFocus();QTest.keyClick(editor.minimap,Qt.Key.Key_End);QTest.qWait(20)
        self.assertGreater(editor.firstVisibleBlock().blockNumber(),1900);QTest.keyClick(editor.minimap,Qt.Key.Key_Home)
        self.assertEqual(editor.textCursor().position(),before);QTest.keyClick(editor.minimap,Qt.Key.Key_Escape);self.assertTrue(editor.hasFocus())
    def test_minimizing_releases_overview_and_restore_rebuilds_without_polling(self):
        editor=self.editor('value=1\n'*1999+'# end');state=self.ready(editor)
        editor.showMinimized();self.until(lambda:state.code is None and not state.timer.isActive())
        editor.showNormal();self.ready(editor);self.assertFalse(state.timer.isActive())
    def test_native_block_view_survives_edits_undo_and_unicode_separators(self):
        editor=self.editor('label="🐍\u0085x"\nvalue=1\n');view=editor._mini_lines;self.assertEqual(view[0],'label="🐍\u0085x"')
        editor.insertPlainText('# new\n');self.assertIs(editor._mini_lines,view);self.assertEqual(view[0],'# new')
        editor.undo();self.assertEqual(view[0],'label="🐍\u0085x"');self.ready(editor)
    def test_300_inserted_lines_move_breakpoint_anchor_and_fresh_diagnostic(self):
        from expertidle.analysis_worker import diagnose
        editor=self.editor('def f():\n    return missing_name\n');editor.breakpoints={2:{}};editor.anchor_breakpoints()
        editor.set_analysis({'revision':editor.revision,'items':diagnose(editor.toPlainText()),'spans':[]});self.ready(editor)
        editor.insertPlainText('# padding\n'*300);self.assertEqual(set(editor.breakpoints),{302})
        self.assertEqual(editor.diagnostics,[])
        editor.set_analysis({'revision':editor.revision,'items':diagnose(editor.toPlainText()),'spans':[]});state=self.ready(editor)
        self.assertEqual(editor.diagnostics[0]['line'],302);self.assertEqual(self.total(state,'warning'),1)
        self.assertEqual(self.total(state,'breakpoint'),1)
    def test_tooltip_at_screen_edge_closes_on_escape_and_blur(self):
        from PySide6.QtCore import QRect
        editor=self.editor('value=1\n'*1999+'# end');state=self.ready(editor)
        area=editor.screen().availableGeometry();editor.move(area.right()-editor.frameGeometry().width()+1,area.bottom()-editor.frameGeometry().height()+1)
        editor.activateWindow();editor.setFocus();self.until(editor.isActiveWindow,seconds=3)
        settle=QEventLoop();QTimer.singleShot(80,settle.quit);settle.exec()
        QTest.mouseMove(editor.minimap,QPoint(80,editor.minimap.height()-3));state.hover_at(QPoint(80,editor.minimap.height()-3))
        self.until(lambda:QToolTip.isVisible() and QToolTip.text().startswith('<b>Строка'))
        tip=next(w for w in self.app.topLevelWidgets() if w.isVisible() and w.metaObject().className()=='QTipLabel')
        self.until(lambda:area.contains(QRect(tip.mapToGlobal(QPoint(0,0)),tip.size())),seconds=3)
        from PySide6.QtTest import QSignalSpy
        clamps=QSignalSpy(state.clamp_timer.timeout);loop=QEventLoop();QTimer.singleShot(200,loop.quit);loop.exec()
        self.assertLess(clamps.count(),5)
        QTest.keyClick(editor,Qt.Key.Key_Escape);self.until(lambda:not QToolTip.isVisible(),seconds=3)
        self.assertFalse(state.hover_timer.isActive())
        editor.activateWindow();editor.setFocus();self.until(editor.isActiveWindow,seconds=3)
        QTest.mouseMove(editor.minimap,QPoint(80,editor.minimap.height()-30));state.hover_at(QPoint(80,editor.minimap.height()-30))
        self.until(lambda:QToolTip.isVisible() and QToolTip.text().startswith('<b>Строка'))
        editor.clearFocus();self.until(lambda:not QToolTip.isVisible(),seconds=3)
        self.assertFalse(state.hover_timer.isActive())
        self.assertFalse(state.clamp_timer.isActive())
    def test_hover_preview_is_bounded_escaped_and_never_executes_source(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel=Path(directory)/'bad';source=f'open({str(sentinel)!r},"w").write("bad")\nvalue="<script>"\n'
            editor=self.editor(source);state=self.ready(editor);QTest.mouseMove(editor.minimap,QPoint(30,10));state.hover_at(QPoint(30,10))
            self.until(lambda:bool(QToolTip.text()),seconds=3)
            self.assertIn('&lt;script&gt;',QToolTip.text());self.assertLess(len(QToolTip.text()),2000);self.assertFalse(sentinel.exists())
            state.source_changed();self.assertFalse(state.hover_timer.isActive())


class WindowOverviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        from expertidle.storage import Settings
        from expertidle.qtui.window import Window
        self.tmp=tempfile.TemporaryDirectory(prefix='ExpertIDLE overview integration ');self.root=Path(self.tmp.name);self.project=self.root/'project';self.project.mkdir()
        self.environment=patch.dict(os.environ,{'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1'});self.environment.start()
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda kind,value,tb:self.errors.append(''.join(traceback.format_exception(kind,value,tb)))
        self.settings=Settings(self.root/'profile');self.settings.data.update(reduced_motion=True,interpreter=sys.executable)
        self.window=Window(self.settings,restore=False);self.window.resize(1460,960);self.window.show();self.window.activateWindow();self.window.window_transition.settle()
        self.window.set_project(self.project,save=False)
    def tearDown(self):
        self.window.shutdown();self.window.hide();self.window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(30)
        self.environment.stop();sys.excepthook=self.old_hook;self.tmp.cleanup();self.assertEqual(self.errors,[])
    until=OverviewGuiTests.until
    ready=OverviewGuiTests.ready
    total=OverviewGuiTests.total
    def file(self,text):
        path=self.project/'main.py';path.write_text(text,encoding='utf-8');editor=self.window.open_path(path);editor.analysis_timer.stop();return editor
    def test_layers_menu_changes_actual_persisted_profile(self):
        from expertidle.storage import Settings
        editor=self.file('value=1\n');state=self.ready(editor)
        def toggle():
            menu=QApplication.activePopupWidget();action=next(a for a in menu.actions() if a.text()=='Изменения Git')
            action.trigger();menu.close()
        QTimer.singleShot(30,toggle);state.menu(editor.minimap.mapToGlobal(QPoint(40,20)))
        self.assertFalse(state.layer('git'));self.assertTrue(state.layer('search'))
        self.assertFalse(Settings(self.settings.directory).data['minimap_layers']['git']);self.assertIsNone(self.window.kernel.process)
    def test_native_qt_tooltip_finishes_ultra_animation_after_wrapper_collection(self):
        import gc
        self.window.motion.set_reduced(False);manager=self.window.surface_transitions
        self.until(self.window.isActiveWindow,seconds=3)
        owner=self.window.editor();QTest.mouseMove(owner.viewport(),QPoint(100,100))
        QToolTip.showText(owner.viewport().mapToGlobal(QPoint(115,115)),'Настоящая Qt-подсказка · Ultra',owner)
        gc.collect();loop=QEventLoop();QTimer.singleShot(700,loop.quit);loop.exec()
        tip=next(w for w in self.app.topLevelWidgets() if w.isVisible() and w.windowType()==Qt.WindowType.ToolTip)
        effect=tip.graphicsEffect();self.assertIsNotNone(effect);self.assertEqual(effect.getProgress(),1.)
        self.assertFalse(effect.isEnabled());pixels=tip.grab().toImage();self.assertTrue(any(pixels.pixelColor(x,pixels.height()//2).alpha() for x in range(pixels.width())))
        identity=id(tip);QToolTip.hideText();loop=QEventLoop();QTimer.singleShot(600,loop.quit);loop.exec()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.assertNotIn(identity,manager.effects);self.assertNotIn(identity,manager._epochs)
    def test_explicit_menu_command_can_move_caret_while_plain_click_cannot(self):
        editor=self.file('value=1\n'*999+'# end');state=self.ready(editor);point=QPoint(40,editor.minimap.height()//2)
        before=editor.textCursor().position();editor.minimap.move_to(point.y());self.assertEqual(editor.textCursor().position(),before)
        from expertidle.minimap_index import line_at
        expected=line_at(point.y(),editor.minimap.height(),editor.document().blockCount())
        def choose():
            menu=QApplication.activePopupWidget();next(a for a in menu.actions() if a.text()=='Переместить каретку сюда').trigger();menu.close()
        QTimer.singleShot(30,choose);state.menu(editor.minimap.mapToGlobal(point))
        self.assertEqual(editor.line_column()[0],expected);self.assertIsNone(self.window.kernel.process)
    def test_real_git_diff_updates_all_three_marker_kinds(self):
        def git(*args):
            result=subprocess.run(['git','-C',str(self.project),*args],capture_output=True,encoding='utf-8',creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            self.assertEqual(result.returncode,0,result.stderr)
        git('init');git('config','user.name','ExpertIDLE fixture');git('config','user.email','fixture@example.invalid');git('config','core.autocrlf','false')
        editor=self.file('a=1\nb=2\nc=3\nd=4\ne=5\nf=6\ng=7\nh=8\n')
        git('add','main.py');git('-c','core.hooksPath='+str(self.root/'no-hooks'),'-c','commit.gpgsign=false','commit','-m','fixture baseline')
        editor.setPlainText('a=1\nb=20\nc=3\ne=5\nf=6\ng=7\nh=8\nnew_value=9\n');editor.analysis_timer.stop()
        self.window.refresh_git_gutter();self.until(lambda:set(editor.git_markers.values())=={'added','modified','deleted'})
        state=self.ready(editor)
        for kind in ('added','modified','deleted'):
            self.assertEqual(self.total(state,'git_'+kind),sum(value==kind for value in editor.git_markers.values()))
        self.assertEqual((self.project/'main.py').read_text(encoding='utf-8'),'a=1\nb=2\nc=3\nd=4\ne=5\nf=6\ng=7\nh=8\n')
        self.assertIsNone(self.window.kernel.process)
    def test_real_find_bar_counts_all_20000_hits_in_overview(self):
        source='value="foo foo"\n'*10000;editor=self.file(source)
        self.window.show_find();bar=self.window.find_bar;bar.query.setText('foo');bar.refresh()
        self.assertTrue(bar.limited);self.assertEqual(len(bar.matches),5000)
        state=self.ready(editor);self.assertEqual(self.total(state,'search'),20000)
        last=LAYERS.index('search')*state.bins+state.bins-1;self.assertGreater(state.counts[last],0)
        bar.query.setText('absent');bar.refresh();self.ready(editor);self.assertEqual(self.total(state,'search'),0)
        self.assertEqual(editor.toPlainText(),source);self.assertIsNone(self.window.kernel.process)
    def test_real_dap_breakpoint_and_step_update_current_marker(self):
        editor=self.file('def twice(value):\n    result=value*2\n    return result\nx=3\ny=twice(x)\nprint(y)\n')
        self.window.toggle_breakpoint(editor,5);self.ready(editor);self.window.start_debug()
        self.until(lambda:editor.execution_line==5 and self.window.debug_frame is not None,seconds=20)
        state=self.ready(editor);self.assertEqual(self.total(state,'debug'),1);self.assertEqual(self.total(state,'breakpoint'),1)
        bucket=(5-1)*state.bins//state.lines;self.assertEqual(state.counts[LAYERS.index('debug')*state.bins+bucket],1)
        self.window.debug_control('next');self.until(lambda:editor.execution_line==6 and self.window.debug_frame is not None,seconds=15);self.ready(editor)
        bucket=(6-1)*state.bins//state.lines;self.assertEqual(state.counts[LAYERS.index('debug')*state.bins+bucket],1)
        self.window.stop_debug();self.ready(editor);self.assertEqual(self.total(state,'debug'),0);self.assertIsNone(self.window.kernel.process)


if __name__=='__main__':unittest.main()
