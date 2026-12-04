"""Actual Qt clicks, real analysis subprocesses, transcript folding and history."""
from __future__ import annotations
import os,sys,time,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import Qt,QPoint,QPointF,QCoreApplication,QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from shiboken6 import isValid
from expertidle.storage import Settings
from expertidle.documents import Document
from expertidle.qtui.window import Window
from expertidle.qtui.design import apply_style,Button
from expertidle.qtui.console import Output
from expertidle.syntax import qt_offset
from expertidle.navigation import source_hash

class NavigationGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.errors=[];self.old_hook=sys.excepthook
        sys.excepthook=lambda typ,exc,tb:self.errors.append(typ.__name__+': '+str(exc))
        self.w=Window(Settings(self.root/'profile'),restore=False);self.w.resize(1500,960);self.w.show();QTest.qWait(70)
        self.w.window_transition.settle();self.w.motion.set_reduced(True)
        self.project=self.root/'project';self.project.mkdir();self.w.set_project(self.project,save=False)
    def tearDown(self):
        d=self.w.code_navigation.dialog
        if d is not None and isValid(d):d.hide();d.deleteLater()
        self.w.shutdown();self.w.hide();self.w.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(35)
        sys.excepthook=self.old_hook;self.tmp.cleanup();self.assertEqual(self.errors,[])
    def until(self,condition,ms=15000):
        end=time.monotonic()+ms/1000
        while not condition() and time.monotonic()<end:QTest.qWait(15)
        self.assertTrue(condition(),self.errors)
    def editor(self,text):
        e=self.w.add_document(Document(text=text));e.analysis_timer.stop();QTest.qWait(20);return e
    def point(self,e,line,col):
        c=QTextCursor(e.document().findBlockByNumber(line-1));c.setPosition(c.block().position()+qt_offset(c.block().text(),col))
        r=e.cursorRect(c);return QPoint(r.x()+max(2,e.fontMetrics().horizontalAdvance('x')//3),r.center().y())
    def click(self,e,line,col,mods=Qt.KeyboardModifier.ControlModifier):
        p=self.point(e,line,col);QTest.mouseClick(e.viewport(),Qt.MouseButton.LeftButton,mods,p)
    def test_ctrl_click_local_function_real_worker(self):
        e=self.editor('def calculate(x):\n    return x*2\n\nanswer=calculate(21)\n')
        before=e.toPlainText();self.click(e,4,9)
        self.until(lambda:e.line_column()==(1,4))
        self.assertEqual(e.toPlainText(),before);self.assertEqual(len(self.w.code_navigation.back),1)
        self.assertEqual(self.w.kernel.state,'offline')
    def test_ctrl_click_alias_cross_file_and_back_forward(self):
        library=self.project/'calc.py';library.write_text('def total(values):\n    return sum(values)\n')
        main=self.project/'main.py';main.write_text('from calc import total as compute\nanswer=compute([20,22])\n')
        e=self.w.open_path(main);self.click(e,2,9)
        self.until(lambda:self.w.editor().model.file.path==library)
        self.assertEqual(self.w.editor().line_column(),(1,4))
        QTest.keyClick(self.w.editor(),Qt.Key.Key_Left,Qt.KeyboardModifier.AltModifier)
        self.until(lambda:self.w.editor() is e)
        QTest.keyClick(e,Qt.Key.Key_Right,Qt.KeyboardModifier.AltModifier)
        self.until(lambda:self.w.editor().model.file.path==library)
    def test_unsaved_import_line_and_disk_intact(self):
        library=self.project/'calc.py';library.write_text('def total(x): return x\n');old=library.read_bytes()
        target=self.w.open_path(library);target.setPlainText('\n\n\ndef total(x): return x+1\n')
        main=self.project/'main.py';main.write_text('from calc import total\ntotal(1)\n');e=self.w.open_path(main);self.click(e,2,2)
        self.until(lambda:self.w.editor() is target)
        self.assertEqual(target.line_column(),(4,4));self.assertEqual(library.read_bytes(),old)
    def test_f12_same_route(self):
        e=self.editor('def hello():pass\nhello()');e.go_to(2,2);QTest.keyClick(e,Qt.Key.Key_F12)
        self.until(lambda:e.line_column()==(1,4))
    def test_f12_read_only(self):
        e=self.editor('def hello():pass\nhello()');e.go_to(2,2);e.setReadOnly(True);QTest.keyClick(e,Qt.Key.Key_F12)
        self.until(lambda:e.line_column()==(1,4));self.assertTrue(e.isReadOnly())
    def test_ctrl_click_read_only(self):
        e=self.editor('def hello():pass\nhello()');e.setReadOnly(True);self.click(e,2,2)
        self.until(lambda:e.line_column()==(1,4))
    def test_plain_click_is_ordinary_edit_position(self):
        e=self.editor('def hello():pass\nhello()');self.click(e,2,2,Qt.KeyboardModifier.NoModifier)
        self.assertEqual(self.w.code_navigation.pending,{});self.assertEqual(e.line_column()[0],2)
    def test_comment_and_string_and_blank_not_links(self):
        e=self.editor('def hello():pass\n# hello()\n"hello()"\nhello()              \n')
        for line,col in [(2,3),(3,3),(4,18)]:self.click(e,line,col)
        self.assertEqual(self.w.code_navigation.pending,{})
    def test_ctrl_right_click_does_not_navigate(self):
        e=self.editor('def hello():pass\nhello()');p=self.point(e,2,2)
        try:
            QTest.mousePress(e.viewport(),Qt.MouseButton.RightButton,Qt.KeyboardModifier.ControlModifier,p)
            self.assertEqual(self.w.code_navigation.pending,{})
        finally:
            # QTest's global button state survives deleting the pressed widget.
            # Balance this press-routing probe without opening its context menu.
            QTest.mouseRelease(self.w,Qt.MouseButton.RightButton,Qt.KeyboardModifier.ControlModifier)
    def test_ctrl_hover_underline_and_release(self):
        e=self.editor('def hello():pass\nhello()')
        p=self.point(e,2,2)
        from PySide6.QtGui import QMouseEvent
        event=QMouseEvent(QEvent.Type.MouseMove,QPointF(p),QPointF(e.viewport().mapToGlobal(p)),Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier)
        QApplication.sendEvent(e.viewport(),event)
        self.assertEqual(e.viewport().cursor().shape(),Qt.CursorShape.PointingHandCursor)
        self.assertTrue(any(x.format.fontUnderline() for x in e.extraSelections()))
        QTest.keyRelease(e,Qt.Key.Key_Control);self.assertIsNone(e._definition_hover)
    def test_non_bmp_utf16_link_position(self):
        e=self.editor('def расчёт():pass\nlabel="🐟"; расчёт()')
        self.click(e,2,13);self.until(lambda:e.line_column()==(1,4))
    def test_drag_not_navigation(self):
        e=self.editor('def hello():pass\nhello()');p=self.point(e,2,2)
        QTest.mousePress(e.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,p)
        QTest.mouseRelease(e.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,p+QPoint(50,0))
        self.assertEqual(self.w.code_navigation.pending,{})
    def test_stale_response_after_edit_ignored(self):
        e=self.editor('def hello():pass\nhello()');e.go_to(2,2);self.w.request_analysis(e,'goto')
        serial=self.w.code_navigation.last_request;revision=e.revision;position=e.textCursor().position()
        e.insertPlainText('x');line=e.line_column()
        self.w.receive_analysis(dict(id=serial,action='goto',editor=e.model.identity,revision=revision,cursor=position,items=[dict(path=None,local=True,name='hello',line=1,column=4)]))
        self.assertEqual(e.line_column(),line);self.assertEqual(self.w.code_navigation.back,[])
    def test_stale_response_after_switch_ignored(self):
        e=self.editor('def hello():pass\nhello()');e.go_to(2,2);self.w.request_analysis(e,'goto');serial=self.w.code_navigation.last_request
        second=self.editor('# another')
        self.w.receive_analysis(dict(id=serial,action='goto',editor=e.model.identity,revision=e.revision,cursor=e.textCursor().position(),items=[dict(path=None,local=True,name='hello',line=1,column=4)]))
        self.assertIs(self.w.editor(),second)
    def test_unsaved_target_changed_during_request_rejected(self):
        p=self.project/'lib.py';p.write_text('def hello():pass');target=self.w.open_path(p)
        e=self.editor('hello()');origin=self.w.code_navigation.here(e)
        expected=source_hash(target.toPlainText());target.setPlainText('\n\ndef hello():pass')
        ok=self.w.code_navigation.jump(dict(path=str(p),name='hello',line=1,column=4,source_hash=expected),origin)
        self.assertFalse(ok);self.assertIs(self.w.editor(),e)
    def test_history_preserves_cursor_after_edits(self):
        e=self.editor('def hello():pass\nhello()');self.click(e,2,2);self.until(lambda:e.line_column()==(1,4))
        e.moveCursor(QTextCursor.MoveOperation.Start);e.insertPlainText('# inserted\n')
        self.w.code_navigation.travel();self.assertEqual(e.line_column()[0],3)
    def test_ambiguous_result_dialog_no_random_jump(self):
        e=self.editor('def first(): pass\ndef second(): pass\nif unknown:\n    f=first\nelse:\n    f=second\nf()')
        self.click(e,7,0);self.until(lambda:self.w.code_navigation.dialog is not None)
        d=self.w.code_navigation.dialog;self.assertEqual(len(d.choices),2);self.assertEqual(e.line_column()[0],7)
        d.choices[1][2]();self.assertIn(e.line_column()[0],(1,2))
    def test_symbol_palette_from_real_unsaved_buffer(self):
        e=self.editor('class A:\n    def run(self): pass\n\nasync def work(): pass')
        QTest.keyClick(e,Qt.Key.Key_O,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.AltModifier)
        self.until(lambda:self.w.code_navigation.dialog is not None)
        d=self.w.code_navigation.dialog
        self.assertEqual([x[0] for x in d.choices],['A','A.run','work']);d.choices[1][2]();self.assertEqual(e.line_column(),(2,8))
    def test_close_target_tab_then_history_forward_reopens(self):
        p=self.project/'lib.py';p.write_text('def f():pass')
        source=self.project/'main.py';source.write_text('from lib import f\nf()')
        e=self.w.open_path(source);self.click(e,2,0);self.until(lambda:self.w.editor().model.file.path==p)
        target=self.w.editor();self.w.code_navigation.travel(True)
        self.w.close_tab(self.w.tabs.indexOf(target));QTest.qWait(30);self.w.code_navigation.travel(False)
        self.assertEqual(self.w.editor().model.file.path,p)

    def test_ctrl_enter_submits_whole_block_from_middle(self):
        text='for i in range(3):\n    print(i)'
        self.w.console.input.set_mode('ready');self.w.console.input.setPlainText(text)
        cursor=self.w.console.input.textCursor();cursor.setPosition(5);self.w.console.input.setTextCursor(cursor)
        received=[]
        with patch.object(self.w,'console_submit',lambda *args:None):
            # Disconnect only the live execute slot; retain real input/key handling.
            self.w.console.submitted.disconnect();self.w.console.input.submitted.connect(received.append)
            QTest.keyClick(self.w.console.input,Qt.Key.Key_Return,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(received,[text]);self.assertEqual(self.w.console.input.toPlainText(),'')
    def test_plain_enter_inside_block_only_inserts_newline(self):
        text='print(42)'
        inp=self.w.console.input;inp.set_mode('ready');inp.setPlainText(text)
        cursor=inp.textCursor();cursor.setPosition(6);inp.setTextCursor(cursor)
        received=[];inp.submitted.connect(received.append)
        QTest.keyClick(inp,Qt.Key.Key_Return)
        self.assertEqual(received,[]);self.assertIn('\n',inp.toPlainText())

    def test_navigation_keeps_one_settings_and_split_sidebar(self):
        self.assertEqual(len([x for x in self.w.findChildren(Button) if x.glyph=='settings']),1)
        self.assertIsNot(self.w.activity_buttons['variables'],self.w.activity_buttons['debug'])

class FoldGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
    def setUp(self):
        self.errors=[];self.old_hook=sys.excepthook;sys.excepthook=lambda k,e,t:self.errors.append(str(e))
        self.o=Output();self.o.resize(800,400);self.o.show();QTest.qWait(10)
    def tearDown(self):
        self.o.hide();self.o.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(10)
        sys.excepthook=self.old_hook;self.assertEqual(self.errors,[])
    def add(self,n=100):
        text=''.join(f'line {i} 🐟\n' for i in range(n));self.o.append(text);self.o.folding.rebuild();return text
    def hidden(self):
        result=[];b=self.o.document().firstBlock()
        while b.isValid():
            if not b.isVisible():result.append(b.blockNumber())
            b=b.next()
        return result
    def test_long_output_collapses_without_modifying_text(self):
        text=self.add();self.assertEqual(len(self.hidden()),99);self.assertEqual(self.o.toPlainText(),text)
    def test_small_output_not_collapsed(self):self.add(12);self.assertEqual(self.hidden(),[])
    def test_gutter_click_expands_and_collapses(self):
        text=self.add();self.o.verticalScrollBar().setValue(0);QTest.qWait(10)
        rows=self.o.folding.gutter.rows();self.assertTrue(rows)
        point=QPoint(12,round(rows[0][0]+8));QTest.mouseClick(self.o.folding.gutter,Qt.MouseButton.LeftButton,pos=point)
        self.assertEqual(self.hidden(),[]);QTest.mouseClick(self.o.folding.gutter,Qt.MouseButton.LeftButton,pos=point)
        self.assertEqual(len(self.hidden()),99);self.assertEqual(self.o.toPlainText(),text)
    def test_search_expands_hidden_match(self):
        self.add();self.o.moveCursor(QTextCursor.MoveOperation.Start);self.assertTrue(self.o.find('line 70'))
        self.assertEqual(self.hidden(),[]);self.assertEqual(self.o.textCursor().selectedText(),'line 70')
    def test_copy_all_includes_hidden_text(self):
        text=self.add();self.o.selectAll();self.o.copy();self.assertEqual(self.app.clipboard().text(),text)
    def test_traceback_never_auto_folded(self):
        text='Error detail\n'*100;self.o.append(text,'stderr');self.o.folding.rebuild()
        self.assertEqual(self.hidden(),[]);self.assertEqual(self.o.toPlainText(),text)
    def test_echo_commands_never_hidden(self):
        self.o.append('>>> start\n','echo');self.add();self.o.append('>>> next\n','echo');self.o.folding.rebuild()
        b=self.o.document().firstBlock()
        while b.isValid():
            if b.text().startswith('>>>'):self.assertTrue(b.isVisible())
            b=b.next()
    def test_streaming_chunks_same_fold(self):
        for i in range(100):self.o.append(f'value={i}\n')
        self.o.folding.rebuild();self.assertEqual(len(self.hidden()),99);self.assertEqual(len(self.o.folding.folds),1)
    def test_explicit_expansion_stays_expanded_during_stream(self):
        self.add();self.o.folding.expand_all();self.o.append('another\n'*20);self.o.folding.rebuild();self.assertEqual(self.hidden(),[])
    def test_toggle_auto_off_reveals_all(self):
        self.add();self.o.folding.set_enabled(False);self.assertEqual(self.hidden(),[])
        self.o.folding.set_enabled(True);self.assertEqual(len(self.hidden()),99)
    def test_clear_releases_folds_and_timer(self):
        self.add();self.o.clear();self.assertEqual(self.o.folding.folds,{});self.assertEqual(self.o.toPlainText(),'');self.assertFalse(self.o.folding.timer.isActive())
    def test_progress_cr_does_not_leave_invisible_tail(self):
        self.add();self.o.append('0%\r100%');self.o.folding.rebuild()
        self.assertIn('100%',self.o.toPlainText());self.assertTrue(self.o.document().lastBlock().isVisible())
    def test_large_output_scrollback_remains_bounded(self):
        self.add(10000);self.assertLessEqual(self.o.document().blockCount(),8000)
        self.assertTrue(self.o.document().firstBlock().isVisible());self.assertIn('line 9999',self.o.toPlainText())
    def test_scroll_does_not_move_gutter(self):
        self.add();self.o.folding.expand_all();QTest.qWait(20);before=self.o.folding.gutter.pos()
        self.o.verticalScrollBar().setValue(30);QTest.qWait(20);self.assertEqual(self.o.folding.gutter.pos(),before)
    def test_two_runs_remain_independent(self):
        self.add(65);self.o.append('>>> next\n','echo');self.add(80);self.assertEqual(len(self.o.folding.folds),2)
        self.o.folding.toggle(next(iter(self.o.folding.folds)));self.assertEqual(len(self.hidden()),79)
    def test_idle_timer_stops(self):
        self.add();QTest.qWait(100);self.assertFalse(self.o.folding.timer.isActive())

if __name__=='__main__':unittest.main()
