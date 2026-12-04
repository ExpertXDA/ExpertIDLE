"""Native-scale Qt evidence. No desktop capture; WPF/DWM explicitly not run."""
from pathlib import Path
import argparse,os,sys,json,tempfile,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--scale',type=float,default=1.);parser.add_argument('--video',action='store_true');args=parser.parse_args()
    directory=ROOT/f'verification/qt12/dpi-{args.scale:g}';directory.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR=str(args.scale))
    from tools.offscreen_display import configure
    configure(directory,args.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QCoreApplication,QEvent
    from PySide6.QtGui import QPainter,QTextCursor
    from PySide6.QtWidgets import QApplication,QDialog,QVBoxLayout,QLabel
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.syntax import spans
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,app_icon
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.log_viewer import LogViewer
    from expertidle.qtui.help_dialog import HelpDialog
    from expertidle.qtui.about_dialog import AboutDialog
    from expertidle.qtui.panes import Palette
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    errors=[];sys.excepthook=lambda k,e,t:errors.append(k.__name__+': '+str(e))
    temp=tempfile.TemporaryDirectory();base=Path(temp.name);s=Settings(base/'profile');w=Window(s,restore=False)
    w.resize(1500,960);extras=[];shots=[];frames=[];images=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(condition,timeout=12000):
        limit=time.monotonic()+timeout/1000
        while not condition() and time.monotonic()<limit:wait(15)
        if not condition():raise AssertionError('Timed out waiting for a real runtime result')
    def composite(surfaces=()):
        pix=w.grab();p=QPainter(pix)
        for obj in surfaces:
            if isValid(obj) and obj.isVisible():
                p.drawPixmap(QPointF(obj.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())),obj.grab())
        p.end();return pix
    def shot(name,surfaces=(),controlled=False):
        pix=composite(surfaces);pix.save(str(directory/(name+'.png')))
        shots.append({'name':name,'width':pix.width(),'height':pix.height(),'dpr':pix.devicePixelRatio(),
                      'timeline_controlled':controlled,'capture':'real Qt surfaces, own application only'})
    def display(d,delay=420):
        extras.append(d);d.ensurePolished();d.move(w.mapToGlobal(QPoint(max(5,(w.width()-d.width())//2),max(5,(w.height()-d.height())//2))))
        d.show();wait(delay);return d
    def close(d):d.reject();wait(360)
    def mid_effect(widget):
        effect=widget.graphicsEffect();a=w.motion.active.get((id(effect),b'progress'))
        if a:a.pause();a.setCurrentTime(round(a.duration()*.45))
        return a
    def record(ms,surfaces=()):
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            started=time.perf_counter();wait(1);pix=composite(surfaces)
            now=time.perf_counter();images.append(pix.toImage());frames.append({'timestamp':now})
            wait(max(1,round(42-(time.perf_counter()-started)*1000)))
    try:
        w.show();project=base/'Project';project.mkdir();p=project/'hello.py'
        source='''# ExpertIDLE · Visual Experience 3.0\nfrom dataclasses import dataclass\n\n@dataclass\nclass Axolotl:\n    name: str\n    energy: int\n\nteam = [Axolotl("Azure", 120),\n        Axolotl("Rose", 140),\n        Axolotl("Lilac", 115)]\n\nfor pet in team:\n    print(f"{pet.name}: {pet.energy}")\n\ntotal = sum(pet.energy for pet in team)\nprint("Total:", total)\n'''
        p.write_text(source,encoding='utf-8');w.set_project(project);e=w.open_path(p);w.run_file()
        until(lambda:w.kernel.state=='ready' and 'Total: 375' in w.console.output.toPlainText())
        until(lambda:e._span_revision==e.revision and bool(e.highlighter.spans));wait(700)
        w.console.input.setPlainText('for pet in team:\n    if pet.energy > 120:\n        print(pet.name)')
        shot('01-workspace')
        e.setPlainText(source+'\naccent = "cyan → pink"\n');e.analysis_timer.stop();e.highlighter._rapid_until=0
        e.highlighter.set_spans(spans(e.toPlainText()),e.toPlainText())
        a=w.motion.active.get((id(e.highlighter),b'bloom'))
        if a:a.pause();a.setCurrentTime(a.duration()//2)
        shot('02-syntax-bloom-midpoint',controlled=True);e.highlighter.finish_bloom();shot('03-syntax-final')
        w.console.output.append('Visual feedback: text is already delivered.\n');f=w.console.output.flow
        a=w.motion.active.get((id(f),b'progress'))
        if a:a.pause();a.setCurrentTime(a.duration()//2)
        shot('04-terminal-flow',controlled=True);f.finish()
        w.show_dock('debug');wait(20);a=mid_effect(w.docks['debug'].widget());shot('05-right-pane-opening',controlled=True)
        w.pane_motion.finish();shot('06-right-pane-final');w.show_dock('variables');wait(300)
        draft=w.console.input.toPlainText();w.show_dock('terminal');wait(20);mid_effect(w.docks['terminal'].widget());shot('07-console-morph',controlled=True)
        w.pane_motion.finish();w.show_dock('console');wait(350);assert w.console.input.toPlainText()==draft
        e2=w.add_document(Document(title='notes.py',text='# No buffer is recreated during transitions.\nmessage = "Hello"\n'))
        mid_effect(e2);shot('08-document-transition',controlled=True);w.pane_motion.finish();w.tabs.setCurrentWidget(e);wait(320)
        helper=display(HelpDialog(w),35);mid_effect(helper);shot('09-owned-dialog-opening',[helper],True)
        helper.graphicsEffect().settle();shot('10-owned-dialog-final',[helper]);helper.reject()
        ghosts=[g for g in w.surface_transitions.ghosts if isValid(g) and not g.finished]
        for g in ghosts:
            a=w.motion.active.get((id(g),b'progress'))
            if a:a.pause();a.setCurrentTime(a.duration()//3)
        shot('11-dialog-closing',controlled=True);w.surface_transitions.finish_all();wait(50)
        log=base/'install.log'
        # Explicit fixture, not a claimed successful Windows install.
        log.write_text('Тестовый журнал · это не результат установки Windows\n'
                       '[INFO] ExpertIDLE 0.3.0-qt.12\n'
                       '[INFO] Встроенный просмотр журнала: только чтение\n'
                       '[INFO] Unicode: журнал, аксолотль\n'
                       '[TEST] Captured stdout: Total: 375\n',encoding='utf-8')
        viewer=display(LogViewer(log,w));shot('12-install-log-viewer',[viewer]);viewer.query.setText('Unicode');viewer.find_next();shot('13-log-search',[viewer]);close(viewer)
        prefs=display(PreferencesDialog(w,w.data,'motion'))
        scroll=prefs.pages.currentWidget();scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum());wait(300);shot('14-new-motion-controls',[prefs]);close(prefs)
        w.apply_preferences({'theme':'Classic Light'});wait(300);viewer=display(LogViewer(log,w));shot('15-light-log-viewer',[viewer]);close(viewer);w.apply_preferences({'theme':'Expert Night'})
        w.apply_preferences({'reduced_motion':True});helper=display(AboutDialog(w),20);shot('16-reduced-motion-about',[helper]);close(helper);w.apply_preferences({'reduced_motion':False});wait(400)
        if args.video:
            w.resize(1280,840);wait(250)
            record(250)
            e.insertPlainText('# Live syntax transition\n');e.analysis_timer.stop();e.highlighter._rapid_until=0;e.highlighter.set_spans(spans(e.toPlainText()),e.toPlainText());record(520)
            w.console.output.append('New output appears immediately.\n');record(450)
            w.show_dock('debug');record(430);w.show_dock('variables');record(430)
            w.show_dock('terminal');record(500);w.show_dock('console');record(500)
            viewer=display(LogViewer(log,w),0);record(650,[viewer]);viewer.query.setText('Unicode');viewer.find_next();record(450,[viewer]);viewer.reject();record(500)
            helper=display(HelpDialog(w),0);record(700,[helper]);helper.reject();record(500)
            w.tabs.setCurrentWidget(e2);record(450);w.tabs.setCurrentWidget(e);record(450)
        assert not errors,errors
        report={'status':'CAPTURED','shots':shots,'scale':args.scale,'errors':errors,'real_stdout':'Total: 375',
            'log_content':'explicit automated fixture; not a Windows installation result','frames':frames,
            'windows_wpf_dwm':'NOT_RUN','presented_fps':'NOT_MEASURED','computer_use':False}
    finally:
        for obj in extras:
            if isValid(obj):obj.hide();obj.deleteLater()
        w.shutdown();w.hide();w.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(70);temp.cleanup()
    if images:
        (directory/'frames').mkdir(exist_ok=True)
        for index,image in enumerate(images):
            path=directory/'frames'/f'{index:04d}.png';image.save(str(path));frames[index]['file']=str(path)
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'scale':args.scale,'shots':len(shots),'frames':len(frames),'errors':errors}))
if __name__=='__main__':main()
