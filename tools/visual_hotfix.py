"""Capture qt.8 dock-regression and unfolding states at real Qt DPRs.

Only QApplication/QTest and owned widget surfaces; no Computer Use or generated
mockups. Timeline-controlled frames are labelled separately from live video.
"""
from pathlib import Path
import argparse,json,os,sys,tempfile,time,subprocess
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def case(scale):
    from tools.offscreen_display import configure
    target=ROOT/'verification/qt8'/f'dpi-{scale:g}';configure(target,scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QEvent,QCoreApplication
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.effects import Reveal
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.panes import Palette
    from tests.test_qt_hotfix_motion import Marker,marker_bounds
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);errors=[];oldhook=sys.excepthook
    sys.excepthook=lambda k,e,t:errors.append(f'{k.__name__}: {e}')
    temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE-visual-');w=None;extra=[];steps=[];checks=[]
    def wait(ms=40):QTest.qWait(ms);app.processEvents()
    def until(predicate,ms=3000):
        end=time.monotonic()+ms/1000
        while not predicate() and time.monotonic()<end:wait(10)
        if not predicate():raise RuntimeError('Qt condition timed out')
    def shot(name,surfaces=(),timeline=False):
        image=w.grab();p=QPainter(image)
        for surface in surfaces:
            if not surface.isVisible():continue
            point=surface.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())
            p.drawPixmap(QPointF(point),surface.grab())
        p.end();path=target/(name+'.png')
        if not image.save(str(path)):raise RuntimeError('Capture failed')
        steps.append({'name':name,'file':path.name,'status':'CAPTURED','dpr':image.devicePixelRatio(),
                      'pixels':[image.width(),image.height()],'timeline_controlled':timeline,
                      'capture':'owned Qt surfaces at actual positions; not a desktop screenshot'})
    def middle(widget):
        until(lambda:widget.graphicsEffect() is not None and (id(widget.graphicsEffect()),b'progress') in w.motion.active)
        effect=widget.graphicsEffect();animation=w.motion.active[(id(effect),b'progress')]
        animation.pause();animation.setCurrentTime(round(animation.duration()*.16));app.processEvents()
        return animation
    try:
        w=Window(Settings(Path(temp.name)/'profile'),restore=False);w.resize(1400,900);w.motion.quality='full';w.motion.economy=False
        w.show();wait(650);shot('01-workspace')
        dock=w.docks['project'];marker=Marker(dock);marker.setGeometry(22,62,14,12);marker.show()
        for _ in range(8):
            dock.setFloating(True);wait(15);dock.setFloating(False);wait(15)
        w.apply_layout('studio');wait(350);marker.raise_();wait(20)
        ratio=w.devicePixelRatioF();point=marker.mapTo(w,QPoint());bbox=marker_bounds(w.grab().toImage())
        expected=(round(point.x()*ratio),round(point.y()*ratio),round((point.x()+14)*ratio)-1,round((point.y()+12)*ratio)-1)
        # Fractional DPR edge coverage can add at most one antialiased pixel.
        if bbox is None or any(abs(a-b)>1 for a,b in zip(bbox,expected)):raise AssertionError((bbox,expected))
        if dock.graphicsEffect() is not None:raise AssertionError('Content effect remains on dock')
        checks.append({'check':'single marker after eight float/redock cycles','status':'PASS','observed':bbox,'expected':expected})
        shot('02-redock-regression-marker');marker.hide();marker.deleteLater();wait(150);shot('03-project-after-redock')
        dock.hide();wait(50);dock.show();wait(300);shot('04-project-reopened')
        prefs=PreferencesDialog(w,w.data,'motion');extra.append(prefs);prefs.show();animation=middle(prefs)
        shot('05-dialog-unfolding',[prefs],True);animation.resume();until(lambda:not prefs.graphicsEffect().isEnabled());shot('06-motion-settings',[prefs])
        prefs.quality.showPopup();popup=QWidget.window(prefs.quality.view());animation=middle(popup)
        shot('07-list-unfolding',[prefs,popup],True);animation.resume();wait(280);prefs.quality.hidePopup();wait(170)
        prefs.reject();wait(180)
        palette=Palette(w,w.motion,'Палитра команд',w.commands);extra.append(palette);palette.show();animation=middle(palette)
        shot('08-palette-unfolding',[palette],True);animation.resume();until(lambda:not palette.graphicsEffect().isEnabled());shot('09-palette-open',[palette])
        palette.close();ghosts=[g for g in w.surface_transitions.ghosts if isValid(g) and not g.finished]
        if ghosts:
            g=ghosts[-1];a=w.motion.active.get((id(g),b'progress'))
            if a:a.pause();a.setCurrentTime(round(a.duration()*.30))
            shot('10-dismissal',timeline=True)
            if a:a.resume()
        else:raise AssertionError('Expected bounded closing surface')
        wait(200)
        menu=w.menuBar().actions()[1].menu();menu.popup(w.mapToGlobal(QPoint(80,25)));a=middle(menu)
        shot('11-menu-unfolding',[menu],True);a.resume();wait(260);menu.close();wait(170)
        w.motion.set_reduced(True);p=PreferencesDialog(w,w.data,'motion');extra.append(p);p.show();wait(160)
        if p.graphicsEffect().isEnabled():raise AssertionError('Reduced Motion left effect enabled')
        shot('12-reduced-motion',[p]);p.close();wait(150)
        checks.append({'check':'reduced motion has no opening effect','status':'PASS'})
        if errors:raise AssertionError(errors)
        report={'status':'CAPTURED','scale':scale,'steps':steps,'checks':checks,'errors':errors,
                'backend':app.platformName(),'windows_dwm':'NOT_RUN','physical_dpi':'NOT_RUN','computer_use':False}
    finally:
        for x in extra:
            if isValid(x):x.close();x.deleteLater()
        if w:w.shutdown();w.hide();w.deleteLater()
        wait(40);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);sys.excepthook=oldhook;temp.cleanup()
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'scale':scale,'images':len(steps),'checks':checks},ensure_ascii=False))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--case',type=float);args=ap.parse_args()
    if args.case is not None:return case(args.case)
    results=[];target=ROOT/'verification/qt8';target.mkdir(exist_ok=True,parents=True)
    for scale in (1,1.25,1.5,1.75,2,2.5):
        env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_SCALE_FACTOR':str(scale)}
        result=subprocess.run([sys.executable,__file__,'--case',str(scale)],env=env,capture_output=True,text=True,timeout=80)
        (target/f'dpi-{scale:g}.log').write_text(result.stdout+'\n'+result.stderr)
        results.append({'scale':scale,'returncode':result.returncode})
        print(scale,result.returncode,flush=True)
        if result.returncode:print(result.stdout,result.stderr,flush=True)
    report={'status':'PASS' if all(r['returncode']==0 for r in results) else 'FAIL','runs':results,
            'scope':'12 hotfix/motion states at six Qt scale factors; not native Windows DPI','computer_use':False}
    (target/'visual-suite.json').write_text(json.dumps(report,indent=2))
    return 0 if report['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
