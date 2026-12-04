"""App-owned preview.4 captures. Offscreen output never claims native DWM glass."""
from __future__ import annotations
from pathlib import Path
import json,os,sys,tempfile,time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    out=ROOT/'verification'/'040'/'visual-usability-preview4';out.mkdir(parents=True,exist_ok=True)
    os.environ['QT_QPA_PLATFORM']='offscreen'
    from PySide6.QtCore import Qt,QCoreApplication,QEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,app_icon
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    errors=[];sys.excepthook=lambda kind,error,tb:errors.append(kind.__name__+': '+str(error))
    temp=tempfile.TemporaryDirectory();base=Path(temp.name);project=base/'project';project.mkdir()
    script=project/'journey.py';script.write_text('''def total(values):\n    result = 0\n    for value in values:\n        result += value\n    return result\n\nitems = [3, 5, 8]\nanswer = total(items)\nprint("Ответ:", answer)\n''',encoding='utf-8')
    window=Window(Settings(base/'profile'),restore=False);window.resize(1440,900);window.show();window.set_project(project);window.open_path(script)
    def wait(ms=20):QTest.qWait(ms);app.processEvents()
    def until(predicate,seconds=20):
        limit=time.monotonic()+seconds
        while not predicate() and time.monotonic()<limit:wait()
        if not predicate():raise TimeoutError('visual scenario timed out')
    shots=[]
    def shot(name):
        image=window.grab();path=out/(name+'.png');image.save(str(path));shots.append({'name':name,'file':str(path),'size':[image.width(),image.height()]})
    try:
        wait(300);shot('01-branded-main-window')
        window.record_execution();controller=window._trace_history;until(lambda:controller.dialog is not None)
        controller.dialog.run();until(lambda:not controller.running and controller.model.count>0);wait(250)
        controller.panel.select(max(0,controller.model.count-2));until(lambda:controller.view is not None);wait(150)
        shot('02-time-travel-simple')
        controller.panel.toggle_details();wait(250);shot('03-time-travel-details')
        controller.panel.toggle_details();wait(80)
        transition=window.window_transition;transition.windows=True
        if not transition.close_after(lambda:None):raise AssertionError('close transition disabled')
        if transition.overlay is None:raise AssertionError('close overlay missing')
        window.motion.cancel(transition.overlay,b'progress');transition.overlay.setProgress(.58);wait(40);shot('04-close-transition');transition.cancel()
        if errors:raise AssertionError(errors)
        report={'status':'CAPTURED','version':'0.4.0-preview.4','computer_use':False,'source':'real QApplication and recorded Python execution',
                'native_windows_glass':'NOT_PROVEN_BY_OFFSCREEN_CAPTURE','presented_fps':'NOT_MEASURED','shots':shots,'errors':errors}
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'status':'CAPTURED','shots':len(shots),'errors':errors}))
    finally:
        window.shutdown();window.hide();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(30);temp.cleanup()

if __name__=='__main__':main()
