"""Real Qt paint/interaction regression: first frame, interrupted transitions,
no duplicate controls, live tabs, themed popup and selection after tree growth.
No Computer Use. Offscreen is not Windows/DWM visual acceptance.
"""
from __future__ import annotations
import argparse,json,os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scale',type=float,default=1);ap.add_argument('--video',action='store_true');a=ap.parse_args()
    directory=ROOT/f'verification/installer-ui/dpi-{a.scale:g}';directory.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR=str(a.scale))
    from tools.offscreen_display import configure
    configure(directory,a.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QEvent,QCoreApplication
    from PySide6.QtGui import QPainter,QTextCursor,QImage
    from PySide6.QtWidgets import QApplication,QDialog
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,Button
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.panes import Palette
    from expertidle.qtui.help_dialog import HelpDialog
    app=QApplication([]);apply_style(app)
    errors=[];sys.excepthook=lambda t,e,tb:errors.append(f'{t.__name__}: {e}')
    temp=tempfile.TemporaryDirectory();base=Path(temp.name);settings=Settings(base/'profile');settings.data['first_run_complete']=True
    w=Window(settings,restore=False);w.resize(1460,920);dialogs=[];shots=[];frames=[];images=[];checks=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(p,ms=12000):
        end=time.monotonic()+ms/1000
        while not p() and time.monotonic()<end:wait(15)
        assert p(),errors
    def composite():
        pix=w.grab();p=QPainter(pix)
        try:
            for d in dialogs:
                if isValid(d) and d.isVisible():p.drawPixmap(QPointF(d.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())),d.grab())
        finally:p.end()
        return pix
    def shot(name):
        pix=composite();pix.save(str(directory/(name+'.png')));shots.append({'name':name,'physical_size':[pix.width(),pix.height()],'dpr':pix.devicePixelRatio()})
    def record(ms):
        if not a.video:wait(ms);return
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            begin=time.perf_counter();wait(1);pix=composite();images.append(pix.toImage());frames.append({'timestamp':time.perf_counter()});wait(max(1,int(45-(time.perf_counter()-begin)*1000)))
    try:
        project=base/'Project';project.mkdir();f=project/'main.py';f.write_text('''# ExpertIDLE · rendering stability\nvalues = [120, 140, 115]\n\ndef total(items):\n    return sum(items)\n\nresult = total(values)\nprint("Total:", result)\n''')
        before=f.read_bytes();w.show();w.set_project(project);e=w.open_path(f);w.run_file()
        until(lambda:w.kernel.state=='ready' and 'Total: 375' in w.console.output.toPlainText());wait(350)
        w.console.input.setPlainText('for value in values:\n    print(value)');draft=w.console.input.toPlainText()
        shot('01-workspace');record(250)
        b=w.add_document(Document(text='# second tab\nanswer = 42\n',title='scratch.py'));b.setReadOnly(False)
        w.tabs.setCurrentWidget(e);effect=e.graphicsEffect();effect.setProgress(.4);effect.setEnabled(True);shot('02-live-page-no-curtain')
        assert effect.source_captures==0
        for i in range(12):w.tabs.setCurrentWidget(b if i%2 else e);wait(9)
        w.tabs.setCurrentWidget(e);record(400);assert f.read_bytes()==before;shot('03-tabs-settled')
        for name in ('variables','debug','git','variables'):
            w.show_dock(name);record(220)
        shot('04-right-panel');w.docks['variables'].hide();w.show_dock('variables');record(220)
        d=PreferencesDialog(w,w.data,'motion');dialogs.append(d);d.show();shot('05-dialog-first-frame');record(450);shot('06-dialog-settled')
        d.reject();wait(20);d.show();record(400);shot('07-reopened-dialog');d.reject();record(200)
        until(lambda:not [g for g in w.surface_transitions.ghosts if isValid(g) and not g.finished],2500)
        p=Palette(w,w.motion,'Команды',[('Сохранить файл','Ctrl+S',lambda:None),('Настройки','Ctrl+,',lambda:None)]);dialogs.append(p);p.show();record(400);shot('08-search-background')
        w.console.output.append('Live background update\n');wait(200);assert p._dimmer.refresh_count>1;p.reject();record(250)
        for i in range(250):(project/f'file_{i:03}.py').write_text(f'n = {i}\n')
        index=w.file_model.index(str(f)) if hasattr(w,'file_model') else w.file_tree.model().index(str(f))
        w.show_dock('project');w.file_tree.setCurrentIndex(index);w.file_tree.scrollTo(index);wait(350);shot('09-project-growth')
        assert len([btn for btn in w.findChildren(Button) if btn.glyph=='settings' and btn.window() is w])==1
        assert w.console.input.toPlainText()==draft;assert w.docks['variables'] is not w.docks['debug']
        w.apply_preferences({'theme':'Classic Light'});wait(350);shot('10-light-theme')
        w.apply_preferences({'theme':'Expert Night','reduced_motion':True});w.resize(1000,700);wait(250);shot('11-compact-reduced-motion')
        assert f.read_bytes()==before;assert not errors,errors
        checks=['real stdout 375','no full-page sourcePixmap','rapid tabs preserve buffers','one settings button','separate variables/debug docks','reopen cancels ghost','live blur updates','250 real files','light and reduced motion']
    finally:
        for d in dialogs:
            if isValid(d):d.hide();d.deleteLater()
        w.shutdown();w.hide();w.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(40);temp.cleanup()
    if images:
        (directory/'frames').mkdir(exist_ok=True)
        for i,im in enumerate(images):
            path=directory/'frames'/f'{i:04d}.png';im.save(str(path));frames[i]['file']=str(path)
    report={'status':'CAPTURED','scale':a.scale,'shots':shots,'frames':frames,'checks':checks,'errors':errors,'windows_native':'NOT_RUN','computer_use':False,'presented_fps':'NOT_MEASURED'}
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({'scale':a.scale,'shots':len(shots),'frames':len(frames),'errors':errors}))
if __name__=='__main__':
    try:main()
    except BaseException:
        import traceback
        traceback.print_exc()
        raise SystemExit(1)
