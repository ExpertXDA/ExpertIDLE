"""qt.12: actual Qt states, document invariants and Windows source contracts.

WPF tests parse sources and templates only. They do NOT execute Windows/.NET.
"""
from __future__ import annotations
import dataclasses
import ctypes
import os
from pathlib import Path
import tempfile
import sys
import time
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt,QCoreApplication,QEvent,QTimer,QPoint
from PySide6.QtGui import QTextCursor,QColor
from PySide6.QtWidgets import QApplication,QDialog,QVBoxLayout,QLabel,QFileDialog,QPlainTextEdit
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.syntax import spans
from expertidle.documents import Document
from expertidle.visual_settings import EFFECTS,animation_preset
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.qtui.theme_runtime import T
from expertidle.qtui.chrome import prepare_dialog,DialogChrome
from expertidle.qtui.surface_motion import SurfaceEffect
from expertidle.qtui.log_viewer import LogViewer,read_tail,MAX_LOG_BYTES
ROOT=Path(__file__).resolve().parents[1]

class NativeVisualContracts(unittest.TestCase):
    """Static equivalent invariants for precompiled Win32, NOT a native Windows run."""
    def setUp(self):self.c=(ROOT/'windows/native/setup_host.c').read_text()
    def test_three_owned_windows_registered(self):
        for cls in ('ExpertSetupWindow','ExpertSetupQuestion','ExpertSetupLog'):self.assertIn(cls,self.c)
    def test_no_notepad_launcher(self):self.assertNotIn('notepad.exe',self.c.lower());self.assertIn('show_log',self.c)
    def test_header_without_gray_caption(self):self.assertGreaterEqual(self.c.count('if(msg==WM_NCCALCSIZE&&w)return 0'),3)
    def test_alpha_prepared_before_show(self):
        s=self.c[self.c.index('void start(void)'):];self.assertLess(s.index('SetLayeredWindowAttributes(main_window,0,0,2)'),s.index('ShowWindow(main_window,5)'))
    def test_close_guard_and_finite_duration(self):self.assertIn('if(phase==3)',self.c);self.assertIn('closing?130:170',self.c)
    def test_tail_bounded_shared_readonly(self):self.assertIn('262144',self.c);self.assertIn('CreateFileW(path,0x80000000,7',self.c)
    def test_log_timer_disposed(self):self.assertIn('KillTimer(hwnd,1);log_window=0',self.c)
    def test_owned_log_actions_and_icon(self):
        for s in ('ID_FIND','ID_COPY','ID_SAVE','ID_PAUSE','brand_icon','GetSaveFileNameW'):self.assertIn(s,self.c)
    def test_source_pack_includes_native_sources(self):
        from tools.build_release import payload
        names={p.relative_to(ROOT).as_posix() for p in payload()};self.assertTrue({'windows/native/setup_host.c','windows/native/common.h','windows/ExpertIDLE.SetupHost.exe'}<=names)

class CaptionContractTests(unittest.TestCase):
    def setUp(self):
        from tests.test_windows_visual import FakeAPI
        from expertidle.native_windows import BackdropBackend
        self.api=FakeAPI();self.backend=BackdropBackend(self.api)
    def test_bgr_colors_and_readback(self):
        result=self.backend.caption(123,'#123456','#FFFFFF','#010203')
        self.assertEqual(result['status'],'APPLIED');self.assertEqual(self.api.values[35],0x563412)
        self.assertEqual(self.api.values[36],0xFFFFFF);self.assertFalse(result['native_visual_verified'])
    def test_high_contrast_resets_defaults(self):
        self.backend.caption(123,'#123456','#FFFFFF','#010203',high_contrast=True)
        self.assertTrue(all(self.api.values[a]==0xFFFFFFFF for a in (34,35,36)))
    def test_invalid_window_not_modified(self):
        self.api.valid_hwnd=False;result=self.backend.caption(123,'#123456','#FFFFFF','#010203')
        self.assertEqual(result['status'],'FAILED');self.assertEqual(self.api.calls,[])
    def test_readback_failure_not_passed(self):
        self.api.fail_get=True;self.assertEqual(self.backend.caption(123,'#123456','#FFFFFF','#010203')['status'],'FAILED')
    def test_invalid_color_rejected(self):
        self.assertEqual(self.backend.caption(123,'bad','#FFFFFF','#010203')['status'],'FAILED')
    @unittest.skipUnless(os.name=='nt','Win32 MSG layout')
    def test_native_message_filter_uses_real_win32_hwnd_field(self):
        from ctypes import wintypes
        from expertidle.qtui.native_backdrop import NativeMessages
        class Controller:
            def __init__(self):self.hwnd=321;self._last_signature='old';self.scheduled=False
            def schedule(self):self.scheduled=True
        controller=Controller();message=wintypes.MSG();message.hWnd=321;message.message=0x031A
        result=NativeMessages(controller).nativeEventFilter('windows_generic_MSG',ctypes.addressof(message))
        self.assertEqual(result,(False,0));self.assertIsNone(controller._last_signature);self.assertTrue(controller.scheduled)

class LocalLogTests(unittest.TestCase):
    def test_unicode_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'install.log';p.write_text('Привет 🦎\nline 2',encoding='utf-8');self.assertEqual(read_tail(p),'Привет 🦎\nline 2')
    def test_read_limit_and_partial_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'install.log';p.write_bytes(('начало\n'+'x'*400000+'\nконец').encode())
            text=read_tail(p);self.assertTrue(text.endswith('конец'));self.assertLess(len(text),MAX_LOG_BYTES+100)
    def test_missing_is_not_created(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'missing.log'
            with self.assertRaises(FileNotFoundError):read_tail(p)
            self.assertFalse(p.exists())

class VisualTransitionsQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda k,e,t:self.errors.append(k.__name__+": "+str(e))
        self.temp=tempfile.TemporaryDirectory();self.settings=Settings(Path(self.temp.name))
        self.window=Window(self.settings,restore=False);self.dialogs=[];self.window.show();QTest.qWait(55)
        # New tests explicitly drive analysis state. Avoid async syntax responses
        # invalidating a controlled timeline after the tested edit.
        for e in self.window.editors():e.analysis_timer.stop()
        self.window.analysis.close()
    def tearDown(self):
        for d in self.dialogs:
            if isValid(d):d.hide();d.deleteLater()
        if isValid(self.window):
            self.window.shutdown();self.window.hide();self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(25);self.temp.cleanup();sys.excepthook=self.old_hook
        self.assertEqual(self.errors,[])
    def wait(self,predicate,timeout=2000):
        deadline=time.monotonic()+timeout/1000
        while not predicate() and time.monotonic()<deadline:QTest.qWait(15)
        self.assertTrue(predicate())
    def edit(self,text='value = 42\nprint(value)\n'):
        e=self.window.editor();e.setPlainText(text);e.analysis_timer.stop();e.highlighter._rapid_until=0
        self.window.pane_motion.finish();return e
    def own(self,d):self.dialogs.append(d);return d
    def bloom(self):
        e=self.edit();h=e.highlighter;h.set_spans(spans(e.toPlainText()),e.toPlainText());return e,h
    def log(self):
        path=Path(self.temp.name)/'install.log';path.write_text('первый\nвторой\n',encoding='utf-8')
        d=self.own(LogViewer(path,self.window));d.show();QTest.qWait(30);return d,path
    def test_bloom_intermediate_color_final_and_undo(self):
        e,h=self.bloom();text=e.toPlainText();revision=e.revision;undo=e.document().availableUndoSteps()
        self.assertTrue(h._changed_spans);a=self.window.motion.active[(id(h),b'bloom')];a.pause();a.setCurrentTime(a.duration()//2)
        self.assertGreater(h.bloom,0);self.assertLess(h.bloom,1)
        ranges=e.document().firstBlock().layout().formats()
        actual=ranges[0].format.foreground().color()
        self.assertNotEqual(actual,QColor(T('syntax.number')))
        h.finish_bloom();self.assertEqual(h.bloom,1);self.assertEqual(e.revision,revision)
        self.assertEqual(text,e.toPlainText());self.assertEqual(undo,e.document().availableUndoSteps())
    def test_bloom_stale_result_ignored(self):
        e=self.edit('x=3');h=e.highlighter
        self.assertFalse(h.set_spans(spans('x=2'),'x=2'))
        self.assertIsNone(e.document().firstBlock().userData())
    def test_bloom_edit_cancels_and_keeps_ranges(self):
        e,h=self.bloom();e.insertPlainText('A');e.analysis_timer.stop()
        self.assertEqual(h.bloom,1)
        self.assertTrue(e.document().firstBlock().layout().formats())
        self.assertTrue(e.document().firstBlock().next().layout().formats())
        self.assertNotIn((id(h),b'bloom'),self.window.motion.active)
    def test_bloom_large_buffer_does_not_animate(self):
        e=self.edit('x=2\n'*31000);h=e.highlighter;h.set_spans([[1,2,1,3,'number']],e.toPlainText())
        self.assertEqual(h.bloom,1);self.assertFalse(h._changed_spans)
    def test_bloom_many_changed_blocks_does_not_animate(self):
        e=self.edit('x=2\n'*100);h=e.highlighter;h.set_spans(spans(e.toPlainText()),e.toPlainText())
        self.assertFalse(h._changed_spans)
    def test_bloom_rapid_edits_are_not_queued(self):
        e=self.edit('x=2');h=e.highlighter;h.edited();h.edited();h.set_spans(spans(e.toPlainText()),e.toPlainText())
        self.assertEqual(h.bloom,1)
    def test_bloom_disabled_and_reduced(self):
        e=self.edit();h=e.highlighter;self.window.motion.set_reduced(True);h.set_spans(spans(e.toPlainText()),e.toPlainText())
        self.assertEqual(h.bloom,1);self.assertFalse(h._changed_spans)
    def test_bloom_scroll_finishes(self):
        e,h=self.bloom();h.finish_bloom(12);self.assertEqual(h.bloom,1)
    def test_output_flow_has_immediate_text(self):
        out=self.window.console.output;self.window.show_dock('console');out.append('alpha 123\n','stdout')
        self.assertIn('alpha 123',out.toPlainText());self.assertGreater(out.flow.started,0)
        text=out.toPlainText();out.flow.set_progress(.5);self.assertEqual(out.toPlainText(),text);out.flow.finish();self.assertFalse(out.flow.rows)
    def test_output_burst_disables_effect_not_output(self):
        out=self.window.console.output;out.append('x'*10000+'\n')
        self.assertIn('x'*10000,out.toPlainText());self.assertFalse(out.flow.rows);self.assertGreater(out.flow.suppressed,0)
    def test_output_selection_stops_animation(self):
        out=self.window.console.output;out.append('select me\n');out.selectAll();self.assertFalse(out.flow.rows)
        text=out.textCursor().selectedText();out.flow.set_progress(.5);self.assertEqual(out.textCursor().selectedText(),text)
    def test_output_order_unchanged_on_stream(self):
        out=self.window.console.output;out.clear()
        for i in range(80):out.append(str(i)+'\n')
        self.assertEqual(out.toPlainText().strip(),'\n'.join(map(str,range(80))))
    def test_terminal_escape_has_no_decorative_repaint_loop(self):
        canvas=self.window.terminal.canvas;canvas.feed('\x1b[2Jabc\rdef')
        self.assertFalse(canvas.flow.rows);self.assertIn('def','\n'.join(canvas.screen.lines()))
    def test_caret_moves_instantly_while_accent_animates(self):
        e=self.edit('a=1\nb=2\nc=3');e.go_to(3)
        self.assertEqual(e.textCursor().blockNumber(),2);self.assertEqual(e.toPlainText(),'a=1\nb=2\nc=3')
    def test_right_panel_switch_animates_live_content(self):
        self.window.show_dock('variables');self.window.show_dock('debug');QTest.qWait(20)
        dock=self.window.docks['debug'];self.assertIsNone(dock.graphicsEffect())
        self.assertIsInstance(dock.widget().graphicsEffect(),SurfaceEffect)
        self.assertGreater(self.window.pane_motion.started,0);self.assertEqual(dock.widget().graphicsEffect().motion_effect,'pane_switch')
    def test_right_quick_switch_keeps_widgets(self):
        before={k:id(d.widget()) for k,d in self.window.docks.items()}
        for i in range(8):self.window.show_dock('variables');self.window.show_dock('debug')
        self.window.pane_motion.finish();self.assertEqual(before,{k:id(d.widget()) for k,d in self.window.docks.items()})
        self.assertTrue(all(not e.isEnabled() for e in self.window.pane_motion.effects.values() if isValid(e)))
    def test_console_morph_preserves_draft_and_selection(self):
        c=self.window.console;c.input.setPlainText('for i in range(3):\n    print(i)')
        cursor=c.input.textCursor();cursor.setPosition(4);cursor.setPosition(12,QTextCursor.MoveMode.KeepAnchor);c.input.setTextCursor(cursor)
        self.window.show_dock('console');QTest.qWait(15);self.window.show_dock('terminal');QTest.qWait(15);self.window.show_dock('console')
        self.assertIn('for i',c.input.toPlainText());self.assertEqual(c.input.textCursor().selectionStart(),4);self.assertEqual(c.input.textCursor().selectionEnd(),12)
        self.assertGreater(self.window.console_morph.transitions,0)
    def test_editor_content_transition_does_not_copy_or_replace_document(self):
        first=self.window.editor();doc=first.document();text=first.toPlainText()
        second=self.window.add_document(Document(title='second.py',text='x=1'));self.window.tabs.setCurrentWidget(first)
        self.assertIs(first.document(),doc);self.assertEqual(first.toPlainText(),text);self.assertIsInstance(first.graphicsEffect(),SurfaceEffect)
    def test_no_new_translucent_dock_children(self):
        for dock in self.window.docks.values():
            if not dock.isFloating():self.assertFalse(dock.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground));self.assertIsNone(dock.graphicsEffect())
    def test_reduced_finishes_pane_transition(self):
        self.window.show_dock('debug');self.window.motion.set_reduced(True)
        for e in self.window.pane_motion.effects.values():self.assertEqual(e.progress,1);self.assertFalse(e.isEnabled())
    def test_owned_dialog_transparent_backing_before_show(self):
        d=self.own(QDialog(self.window));QVBoxLayout(d).addWidget(QLabel('Own dialog'));d.ensurePolished()
        self.assertTrue(d.windowFlags()&Qt.WindowType.FramelessWindowHint);self.assertTrue(d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertIsInstance(d._expert_chrome,DialogChrome);self.assertEqual(d.palette().window().color().alpha(),0)
    def test_owned_dialog_closes_immediately_with_finite_noninteractive_visual(self):
        d=self.own(QDialog(self.window));QVBoxLayout(d).addWidget(QLabel('close'));d.show();QTest.qWait(30);d.reject()
        self.assertFalse(d.isVisible());ghosts=[g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished]
        self.assertTrue(ghosts);self.assertTrue(all(g.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) for g in ghosts))
        self.wait(lambda:not [g for g in ghosts if isValid(g) and not g.finished])
    def test_dialog_reopen_cancels_previous_closing_copy(self):
        d=self.own(QDialog(self.window));QVBoxLayout(d).addWidget(QLabel('X'));d.show();QTest.qWait(20);d.hide();d.show()
        self.assertFalse([g for g in self.window.surface_transitions.ghosts if isValid(g) and not g.finished and g.owner==id(d)])
    def test_file_dialog_not_replaced_by_custom_chrome(self):
        d=self.own(QFileDialog(self.window));self.assertFalse(prepare_dialog(d,self.window.motion));self.assertFalse(getattr(d,'_expert_chrome_ready',False))
    def test_resize_hit_edges(self):
        d=self.own(QDialog(self.window));d.resize(400,250);prepare_dialog(d,self.window.motion)
        self.assertTrue(d._expert_chrome.edges_at(QPoint(1,1))&Qt.Edge.LeftEdge)
        self.assertFalse(d._expert_chrome.edges_at(QPoint(100,100)))
    def test_window_close_fade_calls_once(self):
        transition=self.window.window_transition;calls=[];transition.windows=True
        self.assertTrue(transition.close_after(lambda:calls.append(1)));self.assertIsNotNone(transition.overlay);self.assertTrue(transition.overlay.isVisible())
        transition.complete_close();transition.complete_close()
        self.assertEqual(calls,[1]);self.assertFalse(transition.deadline.isActive())
    def test_window_open_progress_is_not_claimed_native(self):
        t=self.window.window_transition
        if QApplication.platformName()=='offscreen':self.assertFalse(t.native);self.assertEqual(self.window.windowOpacity(),1.)
        t.settle();self.assertEqual(t.level(),1.)
    def test_log_viewer_no_external_editor(self):
        with patch('subprocess.Popen',side_effect=AssertionError('external process')):
            d,p=self.log();self.assertEqual(d.text.toPlainText(),'первый\nвторой\n');self.assertTrue(d.text.isReadOnly())
    def test_log_pauses_and_preserves_selection(self):
        d,p=self.log();d.pause.setChecked(True);p.write_text('new');d.refresh();self.assertIn('первый',d.text.toPlainText())
        d.pause.setChecked(False);d.text.selectAll();d.refresh();self.assertIn('первый',d.text.toPlainText())
        d.text.moveCursor(QTextCursor.MoveOperation.End);d.refresh();self.assertEqual(d.text.toPlainText(),'new')
    def test_log_missing_keeps_readable_status(self):
        p=Path(self.temp.name)/'missing';d=self.own(LogViewer(p,self.window));self.assertIn('ещё не создан',d.status.text());self.assertFalse(p.exists())
    def test_log_search_and_copy_do_not_modify_file(self):
        d,p=self.log();old=p.read_bytes();d.query.setText('второй');d.find_next();d.copy()
        self.assertEqual(self.app.clipboard().text(),'второй');self.assertEqual(p.read_bytes(),old)
    def test_log_timer_stops_on_hide(self):
        d,p=self.log();self.assertTrue(d.timer.isActive());d.hide();self.assertFalse(d.timer.isActive())
    def test_log_save_copy_is_explicit(self):
        d,p=self.log();dest=Path(self.temp.name)/'copy.log'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(dest),'')):d.save_copy()
        self.assertEqual(dest.read_text(),p.read_text())
    def test_log_manual_scroll_preserved(self):
        d,p=self.log();p.write_text('\n'.join(str(i) for i in range(500)));d.refresh();bar=d.text.verticalScrollBar();bar.setValue(20)
        p.write_text(p.read_text()+'\n500');d.refresh();self.assertEqual(bar.value(),20)
    def test_execution_loop_only_while_busy(self):
        trace=self.window.execution_trace;trace.set_state('busy');self.assertIn((id(trace),b'phase'),self.window.motion.active)
        trace.set_state('input');self.assertNotIn((id(trace),b'phase'),self.window.motion.active)
        trace.result(True);self.wait(lambda:(id(trace),b'resultFade') not in self.window.motion.active)
        self.assertEqual(trace.resultFade,0)
    def updater(self):
        from tests.test_distribution import package,archive
        from expertidle.qtui.update_dialog import UpdateDialog
        root=Path(self.temp.name);package(root/'payload','0.3.0-qt.12');path=archive(root/'payload',root/'fixture.eidupdate')
        with patch.dict(os.environ,{'EXPERTIDLE_CONFIG_DIR':str(root/'update-profile')}):
            d=UpdateDialog(path,root/'install',Path(sys.executable))
        self.own(d);d.show();QTest.qWait(40);return d
    def test_updater_log_follows_file_created_later(self):
        d=self.updater();d.open_log();viewer=d.log_viewer;self.assertEqual(viewer.path,d.log_path)
        d.log_path.write_text('fresh install entry',encoding='utf-8');viewer.refresh()
        self.assertEqual(viewer.text.toPlainText(),'fresh install entry');self.assertIsNone(d.worker)
        d.motion.set_reduced(True);d.reject()
    def test_updater_repeated_close_has_one_result(self):
        d=self.updater();results=[];d.finished.connect(results.append);d.reject();d.reject()
        self.assertTrue(d.window_transition.closing);self.wait(lambda:not d.isVisible())
        self.assertEqual(len(results),1);self.assertFalse(d.timer.isActive())
    def test_updater_busy_close_never_kills_or_hides(self):
        d=self.updater();d.started=True;d.reject();self.assertTrue(d.isVisible());self.assertFalse(d._final_done)
        d.started=False;d.motion.set_reduced(True);d.reject()
    def test_deleting_tab_cleans_new_effect_objects(self):
        e=self.window.add_document(Document(text='',title='dispose.py'));e.highlighter._rapid_until=0
        self.window.close_tab(self.window.tabs.indexOf(e));QTest.qWait(400)
        self.assertEqual(self.errors,[])
    def test_new_effects_independently_configurable(self):
        profile=animation_preset('Ultra');profile['syntax_bloom']['enabled']=False;self.window.motion.configure({'animation_effects':profile})
        self.assertFalse(self.window.motion.enabled('syntax_bloom'));self.assertTrue(self.window.motion.enabled('console_morph'))
        self.assertTrue({'pane_switch','terminal_flow','microburst','debug_journey'}<=set(EFFECTS))

if __name__=='__main__':unittest.main()
