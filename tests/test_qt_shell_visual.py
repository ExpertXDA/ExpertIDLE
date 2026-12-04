"""Real QWidget/QTest checks for qt.3 shell, motion and editor interactions."""
from pathlib import Path
import json
import sys
import tempfile
import time
import unittest
from PySide6.QtCore import Qt, QMimeData, QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QGraphicsBlurEffect
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style, Motion, MotionSlider
from expertidle.qtui.console import ConsoleInput, Console
from expertidle.qtui.effects import Reveal
from expertidle.qtui.panes import Palette
from expertidle.qtui.window import Window
from expertidle.storage import Settings
from expertidle.documents import Document

CTRL=Qt.KeyboardModifier.ControlModifier
SHIFT=Qt.KeyboardModifier.ShiftModifier
ALT=Qt.KeyboardModifier.AltModifier

class QtShellVisualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.errors=[];self.old_hook=sys.excepthook
        sys.excepthook=lambda kind,error,tb:self.errors.append(f'{kind.__name__}: {error}')
        self.window=Window(Settings(self.root/'config'),restore=False,start_kernel=False)
        self.window.resize(1500,980);self.window.show();QTest.qWait(80)
        self.input=self.window.console.input;self.window.show_dock('console');self.input.set_mode('ready');self.input.setFocus()
    def tearDown(self):
        try:
            self.window.shutdown();self.window.hide();self.window.deleteLater();QTest.qWait(60);self.assertEqual(self.errors,[])
        finally:sys.excepthook=self.old_hook;self.temp.cleanup()
    def draft(self,text):self.input.load_draft(text)
    def test_shell_nested_autoindent(self):
        QTest.keyClicks(self.input,'for i in range(3):');QTest.keyClick(self.input,Qt.Key.Key_Return)
        self.assertEqual(self.input.toPlainText(),'for i in range(3):\n    ')
        QTest.keyClicks(self.input,'if i:');QTest.keyClick(self.input,Qt.Key.Key_Return)
        self.assertTrue(self.input.toPlainText().endswith('\n        '))
    def test_blank_line_submits_whole_suite_once(self):
        w=ConsoleInput();hits=[];w.submitted.connect(hits.append)
        w.load_draft('if True:\n    print(42)');w.perform_enter();self.assertEqual(hits,[])
        w.perform_enter();self.assertEqual(hits,['if True:\n    print(42)']);self.assertEqual(w.toPlainText(),'');w.deleteLater()
    def test_shift_enter_retains_simple_statement(self):
        self.draft('answer=42');QTest.keyClick(self.input,Qt.Key.Key_Return,SHIFT)
        self.assertEqual(self.input.toPlainText(),'answer=42\n');self.assertIsNone(self.window.kernel.process)
    def test_automatic_else_alignment(self):
        self.draft('if True:\n    pass\n    else');QTest.keyClicks(self.input,':')
        self.assertTrue(self.input.toPlainText().endswith('\nelse:'));QTest.keyClick(self.input,Qt.Key.Key_Return)
        self.assertTrue(self.input.toPlainText().endswith('\n    '))
    def test_tab_backtab_smart_backspace(self):
        self.draft('        ');QTest.keyClick(self.input,Qt.Key.Key_Backspace);self.assertEqual(self.input.toPlainText(),'    ')
        QTest.keyClick(self.input,Qt.Key.Key_Tab);self.assertEqual(self.input.toPlainText(),'        ')
        QTest.keyClick(self.input,Qt.Key.Key_Backtab);self.assertEqual(self.input.toPlainText(),'    ')
    def test_custom_indent_width(self):
        self.input.indent_width=2;self.draft('for i in []:');QTest.keyClick(self.input,Qt.Key.Key_Return)
        self.assertEqual(self.input.toPlainText(),'for i in []:\n  ')
    def test_paste_never_executes_and_strips_prompts(self):
        mime=QMimeData();mime.setText('>>> for i in range(2):\n...     print(i)\n')
        self.input.insertFromMimeData(mime)
        self.assertEqual(self.input.toPlainText(),'for i in range(2):\n    print(i)\n');self.assertIsNone(self.window.kernel.process)
    def test_whole_draft_remains_editable(self):
        self.draft('if True:\n    x=1');self.input.moveCursor(QTextCursor.MoveOperation.Start);QTest.keyClicks(self.input,'# comment');QTest.keyClick(self.input,Qt.Key.Key_Return)
        self.assertTrue(self.input.toPlainText().startswith('# comment\nif True:'));self.assertIsNone(self.window.kernel.process)
    def test_prompts_are_gutter_not_source(self):
        self.draft('if True:\n    pass');self.assertNotIn('>>>',self.input.toPlainText());self.assertTrue(self.input.gutter.isVisible())
    def test_history_preserves_unsubmitted_draft(self):
        self.input.history_model.add('42');self.input.history_model.add('for i in []:\n    pass');self.draft('unfinished(')
        QTest.keyClick(self.input,Qt.Key.Key_P,ALT);self.assertEqual(self.input.toPlainText(),'for i in []:\n    pass')
        QTest.keyClick(self.input,Qt.Key.Key_N,ALT);self.assertEqual(self.input.toPlainText(),'unfinished(')
    def test_input_mode_literal_text_no_history_or_persistence(self):
        self.input.set_mode('input');self.draft('my raw secret:');self.window.console.save_session()
        payload=self.window.console.session_path.read_text();self.assertNotIn('my raw secret',payload)
        hits=[];w=ConsoleInput();w.submitted.connect(hits.append);w.set_mode('input');w.load_draft('  value:  ');w.perform_enter()
        self.assertEqual(hits,['  value:  ']);self.assertEqual(w.history,[]);w.deleteLater()
    def test_saved_history_and_draft_restore_without_execution(self):
        self.input.history_model.add('value=42');self.draft('for i in range(3):\n    ');self.window.console.save_session()
        c=Console(Motion(True),settings=self.window.settings)
        self.assertEqual(c.input.history,['value=42']);self.assertEqual(c.input.toPlainText(),'for i in range(3):\n    ');c.shutdown();c.deleteLater()
    def test_deep_console_session_is_quarantined(self):
        settings=Settings(self.root/'malformed-console');settings.directory.mkdir(parents=True)
        path=settings.directory/'console-session.json';path.write_bytes(b'['*40+b'0'+b']'*40)
        c=Console(Motion(True),settings=settings)
        self.assertEqual(c.input.history,[]);self.assertEqual(c.input.toPlainText(),'')
        self.assertFalse(path.exists());self.assertEqual(len(list(settings.directory.glob('console-session.invalid-*.json'))),1)
        c.shutdown();c.deleteLater()
    def test_ctrl_c_copies_selection_not_interrupt(self):
        hits=[];w=ConsoleInput();w.interruptRequested.connect(lambda:hits.append(1));w.load_draft('selected');w.selectAll();QTest.keyClick(w,Qt.Key.Key_C,CTRL)
        self.assertEqual(QApplication.clipboard().text(),'selected');self.assertEqual(hits,[])
        w.moveCursor(QTextCursor.MoveOperation.End);QTest.keyClick(w,Qt.Key.Key_C,CTRL);self.assertEqual(hits,[1]);w.deleteLater()
    def test_busy_input_rejects_paste(self):
        self.draft('protected');self.input.set_mode('busy');mime=QMimeData();mime.setText('mutation');self.input.insertFromMimeData(mime);self.assertEqual(self.input.toPlainText(),'protected')
    def test_stale_completions_ignored(self):
        self.draft('data.ap');self.input.receive_assist({'source':'old','cursor':3,'items':[{'name':'append','suffix':'pend'}]})
        self.assertFalse(self.input.completion.isVisible())
        self.input.receive_assist({'source':'data.ap','cursor':7,'items':[{'name':'append','suffix':'pend','type':'function'}]})
        self.assertTrue(self.input.completion.isVisible());self.input.completion.activate(self.input.completion.item(0));self.assertEqual(self.input.toPlainText(),'data.append')
    def test_live_console_cell_executes_and_vars_update(self):
        self.draft('result=[]\nfor i in range(4):\n    if i % 2:\n        result.append(i)\nresult')
        QTest.keyClick(self.input,Qt.Key.Key_Return,CTRL)
        until=time.monotonic()+8
        while time.monotonic()<until:
            QTest.qWait(35)
            if '[1, 3]' in self.window.console.output.toPlainText() and self.window.kernel.state=='ready':break
        self.assertIn('[1, 3]',self.window.console.output.toPlainText());self.assertGreater(self.window.variables.topLevelItemCount(),0)
    def test_transcript_is_readonly_with_progress_carriage_returns(self):
        out=self.window.console.output;out.clear();out.append('10%\r20%\r100%\n');self.assertIn('100%',out.toPlainText());self.assertNotIn('10%',out.toPlainText());self.assertTrue(out.isReadOnly())
    def test_search_console_wraparound(self):
        c=self.window.console;c.output.append('alpha\nbeta\nalpha\n');c.find.setText('beta');c.find_next();self.assertEqual(c.output.textCursor().selectedText(),'beta');c.find_next();self.assertEqual(c.output.textCursor().selectedText(),'beta')
    def test_reduced_motion_stops_running_loop(self):
        motion=self.window.motion;button=self.window.run_button;button.set_busy(True);QTest.qWait(30);self.assertTrue(motion.active)
        motion.set_reduced(True);self.assertFalse(motion.active);phase=button.phase;QTest.qWait(60);self.assertEqual(button.phase,phase);button.set_busy(False)
    def test_hidden_running_button_does_not_tick(self):
        b=self.window.run_button;b.set_busy(True);b.hide();QTest.qWait(40);self.assertFalse(any(k[0]==id(b) and k[1]==b'phase' for k in self.window.motion.active));b.set_busy(False)
    def test_command_palette_blurs_only_background(self):
        p=Palette(self.window,self.window.motion,'Палитра команд',self.window.commands);p.show();QTest.qWait(60)
        self.assertIsInstance(p._dimmer.image.graphicsEffect(),QGraphicsBlurEffect);self.assertIsNone(p.search.graphicsEffect())
        QTest.qWait(260);self.assertAlmostEqual(p.delegate.progress,1.);p.close();QTest.qWait(30);self.assertIsNone(p._dimmer);p.deleteLater()
    def test_closing_tab_has_finite_animation(self):
        e=self.window.add_document(Document(text=''));index=self.window.tabs.indexOf(e);self.window.close_tab(index)
        self.assertEqual(self.window.tabs.indexOf(e),-1);self.assertTrue(self.window.tabs.tabBar()._entries);QTest.qWait(300);self.assertFalse(self.window.tabs.tabBar()._entries)
    def test_startup_cover_does_not_delay_editor_or_remain(self):
        self.assertTrue(self.window.editor().isEnabled());QTest.qWait(350);self.assertFalse(self.window.findChildren(Reveal))
    def test_scope_bracket_map_ignores_strings(self):
        e=self.window.add_document(Document(text='def f(x):\n    text = "(not a bracket)"\n    return [x]\n'))
        e.go_to(3,10);QTest.qWait(250);self.assertEqual(e._focus_scope,(1,3));self.assertNotIn(e.toPlainText().index('(not'),e._braces)
    def test_diagnostics_and_runtime_error_are_finite(self):
        e=self.window.add_document(Document(text='x=missing\n'));e.set_analysis({'revision':e.revision,'items':[{'line':1,'column':2,'end_column':9,'severity':'error','message':'Undefined name'}],'spans':[]})
        e.pulse_error(1);QTest.qWait(50);self.assertGreater(e.errorGlow,0)
        # A 950 ms animation is not guaranteed to get its final event at exactly
        # 50+900 ms, especially during DPI/video work. Wait for actual completion
        # within a bounded deadline, retaining exact endpoint assertions.
        import time
        deadline=time.monotonic()+2.5
        keys=((id(e),b'errorGlow'),(id(e),b'diagnosticFade'))
        while time.monotonic()<deadline and any(key in self.window.motion.active for key in keys):QTest.qWait(20)
        self.assertFalse(any(key in self.window.motion.active for key in keys))
        self.assertAlmostEqual(e.errorGlow,0.);self.assertAlmostEqual(e.diagnosticFade,1.)
    def test_multicursor_edits_unicode_and_undo_as_one(self):
        e=self.window.add_document(Document(text='cat cat cat'));e.go_to(1,1);e.select_occurrences();self.assertEqual(len(e._extra_cursors),3)
        e.edit_cursors(text='аксо🐾');self.assertEqual(e.toPlainText(),'аксо🐾 аксо🐾 аксо🐾');e.undo();self.assertEqual(e.toPlainText(),'cat cat cat')
    def test_multicursor_vertical_edit(self):
        e=self.window.add_document(Document(text='a\nb\nc'));e.go_to(1,1);e.add_cursor(True);e.edit_cursors(text='!');self.assertEqual(e.toPlainText(),'a!\nb!\nc')
    def test_debug_readonly_cannot_be_edited_by_custom_handlers(self):
        e=self.window.add_document(Document(text='x=1'));e.setReadOnly(True);e.setFocus()
        for key in (Qt.Key.Key_Return,Qt.Key.Key_Tab,Qt.Key.Key_Backspace):QTest.keyClick(e,key)
        e.duplicate();e.insert_completion({'suffix':'bad'});e.move_lines(True);self.assertEqual(e.toPlainText(),'x=1')
    def test_compact_layout_hides_optional_file_tools(self):
        self.window.resize(1000,700);QTest.qWait(100);self.assertTrue(self.window.file_tools.isHidden());self.assertTrue(self.window.run_button.isVisible())
    def test_motion_slider_keyboard_and_end_value(self):
        slider=MotionSlider(self.window.motion,self.window);slider.setRange(40,200);slider.setValue(100);slider.show();slider.setFocus();QTest.keyClick(slider,Qt.Key.Key_Right);QTest.qWait(220)
        self.assertEqual(slider.value(),101);self.assertAlmostEqual(slider.displayValue,101.);slider.deleteLater()
    def test_motion_slider_reduced_motion_is_immediate(self):
        m=Motion(True);slider=MotionSlider(m,self.window);slider.setRange(40,200);slider.setValue(150);self.assertEqual(slider.displayValue,150.);self.assertFalse(m.active);slider.deleteLater()
    def test_reduced_motion_cleans_active_tab_geometry(self):
        self.window.motion.set_reduced(False);e=self.window.add_document(Document(text=''));self.window.close_tab(self.window.tabs.indexOf(e))
        self.assertTrue(self.window.tabs.tabBar()._entries);self.window.motion.set_reduced(True);QTest.qWait(40)
        self.assertFalse(self.window.tabs.tabBar()._entries);self.assertFalse(self.window.findChildren(Reveal))
    def test_motion_adapts_to_sustained_late_ticks(self):
        m=Motion();clock=100.
        for _ in range(15):clock+=.06;m.observe_frame(clock)
        self.assertTrue(m.economy)
        for _ in range(125):clock+=.016;m.observe_frame(clock)
        self.assertFalse(m.economy)
    def test_shell_matching_brackets_and_string_safety(self):
        self.draft('values = [1, 2]');self.assertEqual(len(self.input.extraSelections()),2)
        self.draft('text = "[not code]"');self.assertEqual(self.input.extraSelections(),[])
    def test_tab_requests_completion_after_identifier(self):
        hits=[];w=ConsoleInput();w.assistRequested.connect(lambda *args:hits.append(args));w.load_draft('items.ap');QTest.keyClick(w,Qt.Key.Key_Tab)
        self.assertEqual(len(hits),1);self.assertEqual(w.toPlainText(),'items.ap');w.deleteLater()
    def test_output_selection_recalled_not_executed(self):
        out=self.window.console.output;out.clear();out.append('>>> value = 42');out.selectAll();QTest.keyClick(out,Qt.Key.Key_Return)
        self.assertEqual(self.input.toPlainText(),'value = 42');self.assertIsNone(self.window.kernel.process)
    def test_axolotl_svg_not_moon(self):
        text=(Path(__file__).resolve().parents[1]/'assets'/'expertidle.svg').read_text()
        self.assertIn('аксолотль',text);self.assertNotIn('moon',text.lower())
    def test_dpi_awareness_requested_before_native_setup_construction(self):
        # The installer is now prebuilt native Win32, not runtime-compiled WPF.
        text=(Path(__file__).resolve().parents[1]/'windows/native/setup_host.c').read_text()
        entry=text[text.index('void start(void)'):]
        self.assertLess(entry.index('SetProcessDpiAwarenessContext'),entry.index('CreateWindowExW'))
        self.assertIn('static int px(int x)',text)

if __name__=='__main__':unittest.main()
