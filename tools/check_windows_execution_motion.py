"""Verify the console, ConPTY terminal and Time Travel motion on Windows."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from expertidle.documents import Document
    from expertidle.qtui.design import Button,apply_style
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings
    from expertidle.terminal_screen import Screen

    app=QApplication([])
    assert app.platformName()=='windows'
    apply_style(app)
    results={}

    def wait_for(predicate,description,seconds=12):
        deadline=time.monotonic()+seconds
        while not predicate() and time.monotonic()<deadline:QTest.qWait(20)
        assert predicate(), description

    def save(widget,name):
        assert widget.grab().save(str(args.output/f'{name}.png'))

    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-execution-motion-') as name:
        root=Path(name)
        window=Window(Settings(root/'profile'),restore=False,start_kernel=False)
        window.interpreter=sys.executable
        window.resize(1370,865);window.show();window.activateWindow()
        window.motion.quality='full'

        def active(owner,prop):
            return (id(owner),prop) in window.motion.active

        def terminal_text(canvas):
            return '\n'.join(''.join(cell.char for cell in row)
                             for row in canvas.screen.iter_rows(0,len(canvas.screen.history)+canvas.screen.rows))

        try:
            QTest.qWait(345)
            assert window._trace_history is None and window.kernel.process is None
            assert window.terminal.session is None
            console=window.console
            window.show_dock('console')
            console.input.load_draft("answer = input('Ответ: ')\nprint('Эхо:', answer)")
            assert window.kernel.process is None
            QTest.keyClick(console.input,Qt.Key.Key_Return,Qt.KeyboardModifier.ControlModifier)
            assert active(console.command_band,b'progress')
            wait_for(lambda:console.input.mode=='input','Python input()')
            assert console.state.text()=='Ожидание ввода'
            save(window.docks['console'],'console-input')
            console.input.setPlainText('motion-response')
            QTest.keyClick(console.input,Qt.Key.Key_Return)
            wait_for(lambda:'Эхо: motion-response' in console.output.toPlainText(),'console output')
            assert 'motion-response' not in console.input.history
            wait_for(lambda:not active(console.output_band,b'progress'),'quiet output')
            QTest.qWait(210)
            console.output.append('Контрольный вывод\n')
            assert active(console.output_band,b'progress')
            QTest.qWait(105)
            save(window.docks['console'],'console-output')
            results['console_submission_input_output']='PASS'

            window.show_terminal()
            terminal=window.terminal
            terminal.cwd=root
            QTest.mouseClick(terminal.start_button,Qt.MouseButton.LeftButton)
            canvas=terminal.canvas
            assert terminal.session and terminal.session.backend=='ConPTY'
            assert terminal.state.text()=='Активен'
            wait_for(lambda:'>' in terminal_text(canvas),'shell prompt')
            QTest.keyClicks(canvas,'echo TERM_MOTION')
            QTest.keyClick(canvas,Qt.Key.Key_Return)
            assert active(canvas,b'cursorPulse')
            wait_for(lambda:terminal_text(canvas).count('TERM_MOTION')>=2,'echoed terminal result')
            save(window.docks['terminal'],'terminal')
            assert terminal.output_band._last>0
            QTest.keyClicks(canvas,'exit')
            QTest.keyClick(canvas,Qt.Key.Key_Return)
            wait_for(lambda:not terminal.timer.isActive(),'terminal exit')
            assert terminal.state.text()=='Завершён' and canvas.session is None and not terminal.stop_button.isEnabled()
            results['terminal_conpty_start_enter_output_exit']='PASS'

            path=root/'recording_motion.py'
            source='def adjust():\n    level = 1\n    level = 2\n    level = 3\n    return level\nresult = adjust()\n'
            path.write_text(source,encoding='utf-8')
            editor=window.add_document(Document.load(path))
            editor.analysis_timer.stop()
            window.show_execution_history()
            trace=window._trace_history
            assert not trace.service.stats()['thread']
            window.record_execution()
            button=next(b for b in trace.dialog.findChildren(Button) if b.text()=='Выполнить с записью')
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            wait_for(lambda:trace.model.count>4 and not trace.running and trace.view is not None,'explicit trace recording')
            panel=trace.panel
            assert panel.slider.isVisible() and not panel.advanced.isVisible()
            panel.select(0)
            assert active(panel.slider,b'trail') and panel.slider.value()==0
            wait_for(lambda:trace.view['index']==0,'first replay step')
            assert active(panel.story,b'phase')
            save(trace.dock,'time-travel')
            QTest.mouseClick(panel.details_button,Qt.MouseButton.LeftButton)
            assert panel.advanced.isVisible() and active(panel.details_band,b'progress')
            found=False
            for step in range(1,trace.model.count):
                panel.select(step)
                wait_for(lambda:trace.view['index']==step,'replay changed variable')
                if active(panel.values,b'phase') and panel.values.changed:
                    found=True;break
            assert found,'a changed value must get its own visible marker'
            save(window,'time-travel-details')
            assert path.read_text(encoding='utf-8')==source
            assert len(trace.model.pages)<=4 and len(panel.values.changed)<=panel.values.MAX_MARKS
            window.resize(1040,720)
            QTest.qWait(135)
            visible_values=panel.values.viewport().visibleRegion().boundingRect()
            assert visible_values.height()>60, (panel.height(),panel.advanced.height(),visible_values)
            assert trace.dock.visibleRegion().boundingRect().contains(trace.dock.rect()),trace.dock.geometry()
            row=panel.table.visualRect(panel.table.currentIndex())
            assert row.intersects(panel.table.viewport().rect()),row
            save(window,'time-travel-compact')
            results['trace_real_record_seek_story_details_values']='PASS'

            window.motion.set_reduced(True)
            panel.select(0)
            wait_for(lambda:trace.view['index']==0,'reduced step')
            assert not any(active(owner,prop) for owner,prop in (
                (panel.slider,b'trail'),(panel.story,b'phase'),(panel.values,b'phase')))
            window.show_dock('console')
            console.input.load_draft('x = 0')
            console.set_state('input')
            console.output.append('Без анимации\n')
            assert not active(console.output_band,b'progress') and not active(console.state,b'phase')
            assert not panel.timer.isActive()
            results['reduced_motion_and_hidden_effects']='PASS'
        finally:
            window.shutdown()
            window.hide()

    screen=Screen(20,20)
    row=screen.blank()
    screen.history.extend([row]*1500)
    def peak(operation):
        tracemalloc.start()
        tracemalloc.reset_peak()
        count=operation()
        _,maximum=tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert count==20
        return maximum
    previous=peak(lambda:len((list(screen.history)+screen.grid)[1490:1510]))
    current=peak(lambda:sum(1 for _ in screen.iter_rows(1490,1510)))
    assert current<previous//4
    results['terminal_visible_rows_python_allocation']={'old_peak_bytes':previous,'new_peak_bytes':current}
    (args.output/'report.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(results,indent=2))


if __name__=='__main__':
    main()
