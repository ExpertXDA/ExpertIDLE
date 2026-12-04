"""Actual app-only Qt frames. No Windows/taskbar/DWM proof is implied."""
from pathlib import Path
import os,sys,tempfile,time,json,subprocess,statistics
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.offscreen_display import configure
from tools.visual_interactions import DEMO

def main():
    target=ROOT/'verification/qt11/showcase';target.mkdir(parents=True,exist_ok=True);os.environ['QT_QPA_PLATFORM']='offscreen';configure(target)
    from PySide6.QtCore import QPoint,QPointF
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QPainter
    from PySide6.QtTest import QTest
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.qtui.about_dialog import AboutDialog
    from expertidle.qtui.onboarding import OnboardingDialog
    from expertidle.qtui.personalization import ThemeEditor
    from expertidle.visual_settings import color_profile
    from expertidle.storage import Settings
    app=QApplication([]);apply_style(app);errors=[];sys.excepthook=lambda k,e,t:errors.append(k.__name__+': '+str(e));temp=tempfile.TemporaryDirectory();base=Path(temp.name)
    file=base/'axolotls.py';file.write_text(DEMO,encoding='utf-8');window=Window(Settings(base/'profile'),restore=False);window.resize(1280,840);frames=[];times=[];events=[];surface=None;extras=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def take():
        pix=window.grab();p=QPainter(pix)
        if surface is not None and surface.isVisible():p.drawPixmap(QPointF(surface.mapToGlobal(QPoint())-window.mapToGlobal(QPoint())),surface.grab())
        p.end();frames.append(pix.toImage());times.append(time.perf_counter())
    def animate(ms):
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            start=time.perf_counter();wait(1);take();wait(max(1,round(50-(time.perf_counter()-start)*1000)))
    def mark(name):events.append({'name':name,'frame':len(frames)})
    def center(dialog):
        extras.append(dialog);dialog.move(window.mapToGlobal(QPoint((window.width()-dialog.width())//2,max(15,(window.height()-dialog.height())//2))));dialog.show()
    try:
        window.show();window.set_project(base);editor=window.open_path(file);window.run_file();deadline=time.monotonic()+12
        while (window.kernel.state!='ready' or '375' not in window.console.output.toPlainText() or editor._span_revision!=editor.revision) and time.monotonic()<deadline:wait(15)
        assert '375' in window.console.output.toPlainText();wait(300);mark('actual Python ready / selected icon');animate(350)
        surface=AboutDialog(window);center(surface);mark('About, exact original artwork, ExpertX_DA');animate(650);surface.reject();surface=None;animate(200)
        surface=OnboardingDialog(Settings(base/'fresh'),window);center(surface);mark('first run, Ultra 65%');animate(650);surface.intensity.setValue(80);animate(250);surface.reject();surface=None;animate(180)
        mark('apply Classic Light, preserve code');text=editor.toPlainText();window.apply_preferences({'theme':'Classic Light'});animate(550);assert text==editor.toPlainText()
        surface=AboutDialog(window);center(surface);mark('About in light theme');animate(500);surface.reject();surface=None;animate(180)
        window.apply_preferences({'theme':'Expert Night'});animate(300)
        surface=ThemeEditor(window,'Моя тема',color_profile());surface.resize(950,680);center(surface);mark('isolated color editor');animate(500);surface.set_color('#172333');animate(450);surface.reject();surface=None;mark('Cancel preserves working theme');animate(400)
        assert not errors,errors
    finally:
        for obj in extras:obj.close();obj.deleteLater()
        window.shutdown();window.hide();window.deleteLater();wait(100);temp.cleanup()
    paths=[]
    for i,image in enumerate(frames):
        path=target/f'frame-{i:04d}.png';image.save(str(path));paths.append(path)
    durations=[b-a for a,b in zip(times,times[1:])]+[.15];concat=target/'frames.txt';concat.write_text(''.join(f"file '{p.as_posix()}'\nduration {d:.6f}\n" for p,d in zip(paths,durations))+f"file '{paths[-1].as_posix()}'\n")
    subprocess.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(concat),'-fps_mode','vfr','-c:v','libx264','-preset','veryfast','-crf','22','-pix_fmt','yuv420p','-movflags','+faststart',str(target/'ExpertIDLE-motion.mp4')],check=True)
    report={'status':'CAPTURED','frames':len(frames),'seconds':sum(durations),'events':events,'capture_interval_median_ms':statistics.median(durations)*1000,'python_stdout':'375','errors':errors,'display_fps':'NOT_MEASURED','windows':'NOT_RUN','scope':'real QApplication/QTest surfaces, composited at actual positions; no desktop capture'}
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
