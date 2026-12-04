"""Record actual qt.8 window/menu/panel reveals; no generated UI frames."""
from pathlib import Path
import os,sys,json,tempfile,time,subprocess,statistics
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.offscreen_display import configure

def main():
    target=ROOT/'verification/qt8/showcase';target.mkdir(parents=True,exist_ok=True);configure(target,1.)
    from PySide6.QtCore import Qt,QPoint,QPointF
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.panes import Palette
    from expertidle.storage import Settings
    from expertidle.qtui.effects import Reveal
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);errors=[];sys.excepthook=lambda k,e,t:errors.append(f'{k.__name__}: {e}')
    temp=tempfile.TemporaryDirectory();w=Window(Settings(Path(temp.name)),restore=False);w.resize(1280,840)
    w.motion.quality='full';w.motion.economy=False
    frames=[];times=[];surfaces=[];extras=[];events=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def capture():
        pix=w.grab();p=QPainter(pix)
        for obj in surfaces:
            if isValid(obj) and obj.isVisible():
                pt=obj.mapToGlobal(QPoint())-w.mapToGlobal(QPoint());p.drawPixmap(QPointF(pt),obj.grab())
        p.end();frames.append(pix.toImage());times.append(time.perf_counter())
    def animate(ms):
        stop=time.perf_counter()+ms/1000
        while time.perf_counter()<stop:
            start=time.perf_counter();wait(1);capture();wait(max(1,round(40-(time.perf_counter()-start)*1000)))
    def mark(name):events.append({'name':name,'frame':len(frames)})
    try:
        w.show();mark('startup');animate(420);wait(600)
        d=w.docks['project'];mark('hide panel');d.hide();animate(250);mark('show panel');d.show();animate(420)
        prefs=PreferencesDialog(w,w.data,'motion');extras.append(prefs);surfaces[:]=[prefs];mark('open settings');prefs.show();animate(650)
        prefs.quality.showPopup();surfaces.append(QWidget.window(prefs.quality.view()));mark('open list');animate(400)
        mark('close list');prefs.quality.hidePopup();surfaces[:]=[prefs];animate(220)
        prefs.pages.currentWidget().verticalScrollBar().setValue(prefs.pages.currentWidget().verticalScrollBar().maximum());animate(180)
        mark('preview window');prefs.preview_surface();preview=prefs._surface_preview;surfaces.append(preview);animate(500)
        mark('close preview');preview.accept();surfaces[:]=[prefs];animate(200)
        mark('close settings');prefs.reject();surfaces.clear();animate(240)
        palette=Palette(w,w.motion,'Палитра команд',w.commands);extras.append(palette);surfaces[:]=[palette];mark('open command palette');palette.show();animate(550)
        palette.search.setText('сохранить');animate(250);mark('close command palette');palette.close();surfaces.clear();animate(240)
        menu=w.menuBar().actions()[1].menu();surfaces[:]=[menu];mark('open menu');menu.popup(w.mapToGlobal(QPoint(80,25)));animate(400)
        menu.setActiveAction(menu.actions()[0]);menu.highlight(menu.actions()[0]);animate(180);mark('close menu');menu.close();surfaces.clear();animate(200)
        mark('float project');d.setFloating(True);d.move(w.mapToGlobal(QPoint(100,130)));surfaces[:]=[d];animate(450)
        mark('redock project');d.setFloating(False);surfaces.clear();w.apply_layout('studio');animate(500)
        w.grab().save(str(target/'workspace.png'))
        if errors:raise RuntimeError(errors)
    finally:
        for obj in extras:
            if isValid(obj):obj.close();obj.deleteLater()
        w.shutdown();w.hide();w.deleteLater();wait(80);temp.cleanup()
    paths=[]
    for i,image in enumerate(frames):
        path=target/f'frame-{i:04d}.png';image.save(str(path));paths.append(path)
    durations=[b-a for a,b in zip(times,times[1:])]+[.12]
    concat=target/'frames.txt'
    concat.write_text(''.join(f"file '{p.as_posix()}'\nduration {d:.6f}\n" for p,d in zip(paths,durations))+f"file '{paths[-1].as_posix()}'\n")
    video=target/'ExpertIDLE-motion.mp4'
    subprocess.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(concat),'-fps_mode','vfr','-c:v','libx264','-preset','veryfast','-crf','22','-pix_fmt','yuv420p','-movflags','+faststart',str(video)],check=True)
    from PIL import Image
    gif=[]
    for path in paths:
        with Image.open(path) as im:
            im=im.convert('RGB');im.thumbnail((960,630));gif.append(im.quantize(colors=96,method=Image.Quantize.FASTOCTREE))
    gif[0].save(target/'ExpertIDLE-motion.gif',save_all=True,append_images=gif[1:],duration=[max(20,round(d*1000)) for d in durations],loop=0,optimize=False)
    report={'status':'CAPTURED','frames':len(frames),'seconds':sum(durations),'events':events,'capture_median_ms':statistics.median(durations)*1000,
            'errors':errors,'computer_use':False,'presented_fps':'NOT_MEASURED','speed':1.0,'quality':'full',
            'note':'Actual Qt surfaces composed at actual positions; no native Windows compositor; capture timing is not display FPS.'}
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
