"""Stage 0 Qt regression evidence. This is NOT a Windows installer capture."""
from pathlib import Path
import argparse,os,sys,json,tempfile,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scale',type=float,default=1);ap.add_argument('--video',action='store_true');a=ap.parse_args()
    directory=ROOT/f'verification/installer0/dpi-{a.scale:g}';directory.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR=str(a.scale))
    from tools.offscreen_display import configure
    configure(directory,a.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QEvent,QCoreApplication
    from PySide6.QtGui import QPainter,QTextCursor,QMouseEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,app_icon,Button
    from expertidle.syntax import qt_offset
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    errors=[];sys.excepthook=lambda typ,exc,tb:errors.append(typ.__name__+': '+str(exc))
    temp=tempfile.TemporaryDirectory();base=Path(temp.name)
    w=Window(Settings(base/'profile'),restore=False);w.resize(1500,960)
    shots=[];frames=[];images=[];checks=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(test,seconds=15):
        end=time.monotonic()+seconds
        while not test() and time.monotonic()<end:wait(15)
        assert test(),errors
    def composite():
        pix=w.grab();p=QPainter(pix);d=w.code_navigation.dialog
        if d is not None and isValid(d) and d.isVisible():p.drawPixmap(QPointF(d.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())),d.grab())
        p.end();return pix
    def shot(name):
        pix=composite();pix.save(str(directory/(name+'.png')))
        shots.append(dict(name=name,width=pix.width(),height=pix.height(),dpr=pix.devicePixelRatio()))
    def record(ms):
        if not a.video:wait(ms);return
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            begin=time.perf_counter();wait(1);pix=composite();frames.append({'timestamp':time.perf_counter()});images.append(pix.toImage());wait(max(1,round(45-(time.perf_counter()-begin)*1000)))
    def point(e,line,col):
        cursor=QTextCursor(e.document().findBlockByNumber(line-1));cursor.setPosition(cursor.block().position()+qt_offset(cursor.block().text(),col));r=e.cursorRect(cursor)
        return QPoint(r.x()+max(2,e.fontMetrics().horizontalAdvance('x')//3),r.center().y())
    def navigate(e,line,col):QTest.mouseClick(e.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,point(e,line,col))
    try:
        project=base/'Navigation';project.mkdir()
        library=project/'energy.py';library.write_text('''"""Helpers for the axolotl team."""\n\ndef total(values):\n    """Sum the team energy without changing the input."""\n    return sum(values)\n\n\nclass Team:\n    def __init__(self, name):\n        self.name = name\n\n    def describe(self):\n        return f"Team: {self.name}"\n''')
        main=project/'main.py';main.write_text('''# ExpertIDLE · Ctrl + click navigation\nfrom energy import total as count_energy\n\nteam = {\n    "Azure": 120,\n    "Rose": 140,\n    "Lilac": 115,\n}\n\nresult = count_energy(team.values())\nprint("Total:", result)\n\n# Ctrl + click on count_energy: open the implementation.\n# Alt + Left / Alt + Right: navigate back / forward.\n''')
        before={p.name:p.read_bytes() for p in (library,main)}
        w.show();w.set_project(project);e=w.open_path(main);w.run_file()
        until(lambda:w.kernel.state=='ready' and 'Total: 375' in w.console.output.toPlainText())
        until(lambda:e._span_revision==e.revision and bool(e.highlighter.spans));wait(500)
        w.show_dock('variables');w.console.input.setPlainText('for name in team:\n    print(name)');draft=w.console.input.toPlainText()
        shot('01-code-navigation-workspace')
        p=point(e,10,12);event=QMouseEvent(QEvent.Type.MouseMove,QPointF(p),QPointF(e.viewport().mapToGlobal(p)),Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier)
        QApplication.sendEvent(e.viewport(),event);wait(60);shot('02-ctrl-hover-link');record(400)
        navigate(e,10,12);record(900);until(lambda:w.editor().model.file.path==library);wait(250)
        assert w.editor().line_column()==(3,4);shot('03-definition-import-alias');record(400)
        QTest.keyClick(w.editor(),Qt.Key.Key_Left,Qt.KeyboardModifier.AltModifier);record(500);until(lambda:w.editor() is e);shot('04-back-to-call-site')
        QTest.keyClick(e,Qt.Key.Key_Right,Qt.KeyboardModifier.AltModifier);record(500);until(lambda:w.editor().model.file.path==library)
        target=w.editor();QTest.keyClick(target,Qt.Key.Key_O,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.AltModifier)
        until(lambda:w.code_navigation.dialog is not None);wait(350);shot('05-symbols-functions-and-classes');record(600)
        w.code_navigation.dialog.reject();wait(250)
        assert w.console.input.toPlainText()==draft
        checks.append('Real Ctrl+click resolves imported alias; Alt arrows and symbol palette; no file writes or execution on click')
        # Actual user-code worker output, not an inserted presentation fixture.
        w.console.input.setPlainText('for index in range(120):\n    print(f"Measurement {index:03d}: accepted")')
        w.console.input.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClick(w.console.input,Qt.Key.Key_Return,Qt.KeyboardModifier.ControlModifier)
        until(lambda:w.kernel.state=='ready' and 'Measurement 119: accepted' in w.console.output.toPlainText())
        w.console.output.folding.rebuild();folds=w.console.output.folding;o=w.console.output
        until(lambda:any(f.count>=120 and f.collapsed for f in folds.folds.values()))
        f=next(f for f in folds.folds.values() if f.count>=120)
        cursor=QTextCursor(f.header);o.setTextCursor(cursor);o.ensureCursorVisible();wait(100)
        text=o.toPlainText();shot('06-long-output-folded');record(400)
        rows=folds.gutter.rows();row=next(r for r in rows if r[2].identity==f.identity)
        QTest.mouseClick(folds.gutter,Qt.MouseButton.LeftButton,pos=QPoint(12,round(row[0]+8)));wait(120)
        assert not f.collapsed;assert o.toPlainText()==text;shot('07-long-output-expanded');record(600)
        folds.toggle(f.identity);wait(80);o.moveCursor(QTextCursor.MoveOperation.Start);assert o.find('Measurement 070: accepted');wait(120)
        assert not f.collapsed;assert o.toPlainText()==text;shot('08-search-reveals-hidden-text');record(500)
        checks.append('Real 120-line Python output folded/expanded; hidden text found; transcript byte-for-byte retained')
        o.moveCursor(QTextCursor.MoveOperation.End);w.tabs.setCurrentWidget(e)
        w.apply_preferences({'theme':'Classic Light'});wait(400);shot('09-light-theme-navigation')
        w.apply_preferences({'theme':'Expert Night','reduced_motion':True});w.resize(1000,700);wait(300);shot('10-compact-reduced-motion')
        assert len([b for b in w.findChildren(Button) if b.glyph=='settings'])==1
        assert {p.name:p.read_bytes() for p in (library,main)}==before
        assert not errors,errors
        report=dict(status='CAPTURED',scale=a.scale,shots=shots,frames=frames,checks=checks,errors=errors,
                    computer_use=False,real_stdout='Total: 375 / Measurement 119: accepted',windows_native='NOT_RUN',presented_fps='NOT_MEASURED')
    except Exception:
        import traceback
        traceback.print_exc()
        (directory/'failure.json').write_text(json.dumps({'errors':errors,'kernel':w.kernel.state,'input_mode':w.console.input.mode,'input_readonly':w.console.input.isReadOnly(),'transcript':w.console.output.toPlainText(),'draft':w.console.input.toPlainText(),'shots':[s['name'] for s in shots],'traceback':traceback.format_exc()},ensure_ascii=False,indent=2))
        raise
    finally:
        d=w.code_navigation.dialog
        if d is not None and isValid(d):d.hide();d.deleteLater()
        w.shutdown();w.hide();w.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(50);temp.cleanup()
    if images:
        (directory/'frames').mkdir(exist_ok=True)
        for i,image in enumerate(images):
            path=directory/'frames'/f'{i:04d}.png';image.save(str(path));frames[i]['file']=str(path)
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(scale=a.scale,shots=len(shots),frames=len(frames),errors=errors)))
if __name__=='__main__':main()
