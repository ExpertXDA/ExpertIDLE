"""Live qt.5 showcase: execution, shell indentation, search, menus and Git history.
Every frame is captured by this script; no Computer Use or synthetic application UI.
"""
from pathlib import Path
import json, os, sys, subprocess, statistics, math, tempfile, time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.showcase_qt4 import SOURCE
from tools.offscreen_display import configure
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.storage import Settings


def main():
    target=ROOT/'verification/qt5/showcase';target.mkdir(parents=True,exist_ok=True)
    configure(target,float(os.environ.get('QT_SCALE_FACTOR','1')))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);errors=[]
    sys.excepthook=lambda kind,exc,tb:errors.append(kind.__name__+': '+str(exc))
    temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE-qt5-showcase-');root=Path(temp.name)
    project=root/'Axolotl Lab';project.mkdir();source=project/'main.py';source.write_text(SOURCE,encoding='utf-8')
    palette=project/'palette.py';palette.write_text('CYAN = "#79DFFF"\nPINK = "#FF99C8"\n',encoding='utf-8')
    def git(*args):subprocess.run(['git',*args],cwd=project,capture_output=True,check=True)
    git('init','-q','-b','main');git('config','user.name','ExpertIDLE demo');git('config','user.email','demo@example.invalid')
    git('add','.');git('commit','-qm','Добавить лабораторию аксолотлей')
    palette.write_text(palette.read_text()+'LILAC = "#C8B6FF"\n',encoding='utf-8');git('add','.');git('commit','-qm','Дополнить фирменную палитру')
    source.write_text(SOURCE.replace('energy: int = 100','energy: int = 125'),encoding='utf-8');git('add','.');git('commit','-qm','Увеличить запас энергии команды')
    w=Window(Settings(root/'profile'),restore=False);w.resize(1500,980);w.show();w.set_project(project,save=False);e=w.open_path(source);w.open_path(palette);w.tabs.setCurrentWidget(e)
    w.resizeDocks([w.docks['project'],w.docks['variables']],[215,310],Qt.Orientation.Horizontal);w.resizeDocks([w.docks['console']],[260],Qt.Orientation.Vertical)
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(predicate,timeout=10):
        stop=time.monotonic()+timeout
        while time.monotonic()<stop:
            wait(30)
            if predicate():return
        raise RuntimeError('Showcase condition timed out')
    frames=[];times=[];surfaces=[];floating=None
    def capture(name=None):
        pix=w.grab()
        if floating is not None and floating.isVisible():
            point=floating.mapToGlobal(QPoint(0,0))-w.mapToGlobal(QPoint(0,0));p=QPainter(pix);p.drawPixmap(QPointF(point),floating.grab());p.end()
        if name:pix.save(str(target/name))
        else:frames.append(target/f'frame-{len(frames):04}.png');surfaces.append(pix.toImage());times.append(time.perf_counter())
    def animate(ms):
        deadline=time.perf_counter()+ms/1000
        while time.perf_counter()<deadline:
            started=time.perf_counter();capture();wait(max(1,round(45-(time.perf_counter()-started)*1000)))
    wait(1500);w.run_file();until(lambda:w.kernel.state=='ready' and 'Аксолотли на месте.' in w.console.output.toPlainText())
    w.console.input.load_draft('sum(friend.energy for friend in team)');w.console.input.perform_enter(force=True)
    until(lambda:w.kernel.state=='ready' and '375' in w.console.output.toPlainText())
    w.console.input.load_draft('for friend in team:');QTest.keyClick(w.console.input,Qt.Key.Key_Return);QTest.keyClicks(w.console.input,'if friend.energy > 50:');QTest.keyClick(w.console.input,Qt.Key.Key_Return)
    assert w.console.input.toPlainText().endswith('\n        ')
    e.go_to(14,8);wait(450);capture('workspace.png');animate(350)
    w.show_find(True);w.find_text.setText('energy');w.find_bar.refresh();w.find_bar.navigate();animate(320);capture('search.png')
    w.find_bar.navigate();animate(280);w.find_bar.navigate();animate(280)
    w.find_bar.case.setChecked(True);animate(180);w.find_bar.case.setChecked(False);animate(200)
    w.find_bar.dismiss();animate(240)
    menu=w.menuBar().actions()[1].menu();floating=menu;menu.popup(w.mapToGlobal(QPoint(85,25)));animate(180)
    for action in [menu.actions()[3],menu.actions()[7],menu.actions()[-2]]:
        menu.setActiveAction(action);menu.highlight(action);animate(200)
    capture('menu.png');menu.close();floating=None;animate(180)
    w.message('Поиск завершён. Файлы на диске не изменены.');animate(350);capture('notification.png');animate(250)
    card=w.notifications.cards[-1];card.dismiss();animate(230)
    w.show_history();history=w.history_dialog;floating=history
    until(lambda:history.list.count()==3 and not history.diff.toPlainText().startswith('Загрузка'))
    animate(350);capture('git-history.png')
    history.list.setCurrentRow(1);until(lambda:'LILAC' in history.diff.toPlainText());animate(400)
    history.filter.setText('энерг');animate(230);history.filter.clear();animate(220);history.reject();floating=None;animate(200)
    w.resize(1000,700);wait(300);w.show_find(True);w.find_text.setText('friend');w.find_bar.refresh();animate(300);capture('compact.png')
    w.find_bar.dismiss();w.resize(1500,980);wait(350)
    w.motion.set_reduced(True);w.show_find();w.find_text.setText('team');w.find_bar.refresh();capture('reduced-motion.png');animate(200);w.find_bar.dismiss();w.motion.set_reduced(False)
    w.console.input.clear();w.notifications.clear();w.shutdown();w.hide();w.deleteLater();wait(150);temp.cleanup()
    if errors:raise RuntimeError('; '.join(errors))
    for path,image in zip(frames,surfaces):image.save(str(path))
    surfaces.clear();durations=[max(.01,b-a) for a,b in zip(times,times[1:])];durations.append(statistics.median(durations))
    listing=target/'frames.ffconcat';lines=['ffconcat version 1.0']
    for path,duration in zip(frames,durations):lines.extend(["file '"+path.name+"'",f'duration {duration:.6f}'])
    lines.append("file '"+frames[-1].name+"'");listing.write_text('\n'.join(lines)+'\n')
    # Compact frames are padded, never enlarged or presented as DPI proof.
    subprocess.run(['ffmpeg','-y','-hide_banner','-loglevel','error','-f','concat','-safe','0','-i',str(listing),'-vf','pad=1500:980:0:0:color=black','-c:v','libx264','-preset','veryfast','-threads','2','-crf','20','-pix_fmt','yuv420p','-fps_mode','vfr','-movflags','+faststart',str(target/'ExpertIDLE-motion.mp4')],check=True)
    from PIL import Image
    images=[]
    for path in frames:
        with Image.open(path) as image:
            canvas=Image.new('RGB',(1500,980));canvas.paste(image.convert('RGB'),(0,0));canvas.thumbnail((1050,686));images.append(canvas)
    images=[image.quantize(colors=96,method=Image.Quantize.FASTOCTREE) for image in images]
    images[0].save(target/'ExpertIDLE-motion.gif',save_all=True,append_images=images[1:],duration=[max(20,round(d*1000)) for d in durations],loop=0,optimize=False)
    report={'status':'CAPTURED','frames':len(frames),'duration_seconds':sum(durations),'capture_interval_median_ms':statistics.median(durations)*1000,'capture_interval_p95_ms':sorted(durations)[math.ceil(.95*len(durations))-1]*1000,'presented_fps':'NOT_MEASURED','backend':app.platformName(),'computer_use':False,'errors':errors,'notes':['Live QApplication/QTest, real Python stdout and real temporary Git repository.','Floating menu/dialog are real Qt surfaces composed at actual positions for offscreen backend.','No formatter result is simulated in this showcase.','Compact frames padded only for video/GIF encoding; individual PNG keeps actual dimensions.']}
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
