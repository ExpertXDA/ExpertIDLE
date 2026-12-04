"""Capture actual qt.4 interactions, including a real Python run and shell block.
No Computer Use. No invented code output or synthetic UI screenshots.
"""
from pathlib import Path
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PySide6.QtCore import Qt,QPoint,QPointF,QTimer,QEventLoop
from PySide6.QtGui import QPainter,QTextCursor
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.qtui.panes import Palette
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.documents import Document
from expertidle.storage import Settings

SOURCE='''"""Небольшая лаборатория цветов."""
from dataclasses import dataclass
from time import sleep


@dataclass
class Axolotl:
    name: str
    color: str
    energy: int = 100


def make_team() -> list[Axolotl]:
    return [
        Axolotl("Aqua", "#79DFFF"),
        Axolotl("Pixel", "#FF99C8"),
        Axolotl("Nova", "#C8B6FF"),
    ]


team = make_team()
for friend in team:
    print(f"{friend.name:6} {friend.color}  {friend.energy}%")
    sleep(0.25)

print("Готово! Аксолотли на месте.")
'''

def main():
    from tools.offscreen_display import configure
    configure(ROOT/"verification/qt4",float(os.environ.get("QT_SCALE_FACTOR","1")))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app)
    target=ROOT/'verification'/'qt4'/'showcase';target.mkdir(parents=True,exist_ok=True)
    errors=[];sys.excepthook=lambda kind,error,tb:errors.append(f'{kind.__name__}: {error}')
    temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE-showcase-');root=Path(temp.name)
    project=root/'Axolotl Lab';project.mkdir();source=project/'main.py';source.write_text(SOURCE,encoding='utf-8')
    (project/'palette.py').write_text('CYAN = "#79DFFF"\nPINK = "#FF99C8"\nLILAC = "#C8B6FF"\n',encoding='utf-8')
    subprocess.run(['git','init','-q','-b','main'],cwd=project,check=True)
    subprocess.run(['git','add','.'],cwd=project,check=True)
    subprocess.run(['git','-c','user.name=ExpertIDLE demo','-c','user.email=demo@localhost','commit','-qm','Palette baseline'],cwd=project,check=True)
    source.write_text(SOURCE.replace('energy: int = 100','energy: int = 125'),encoding='utf-8')
    window=Window(Settings(root/'profile'),restore=False,start_kernel=False);window.resize(1500,980);window.show()
    def wait(ms=100):QTest.qWait(ms);app.processEvents()
    window.set_project(project,save=False);editor=window.open_path(source);window.open_path(project/'palette.py');window.tabs.setCurrentWidget(editor)
    window.resizeDocks([window.docks['project'],window.docks['variables']],[200,300],Qt.Orientation.Horizontal)
    window.resizeDocks([window.docks['console']],[295],Qt.Orientation.Vertical)
    editor.go_to(14,8);wait(800)
    frames=[];timestamps=[];images_in_memory=[];current_modal=None
    def capture(name=None):
        pix=window.grab()
        if current_modal and current_modal.isVisible():
            pos=current_modal.mapToGlobal(QPoint(0,0))-window.mapToGlobal(QPoint(0,0));p=QPainter(pix);p.drawPixmap(QPointF(pos),current_modal.grab());p.end()
        path=target/(name or f'frame-{len(frames):04}.png')
        if name is None:
            frames.append(path);timestamps.append(time.perf_counter());images_in_memory.append(pix.toImage())
        else:pix.save(str(path))
    def animate(ms):
        until=time.perf_counter()+ms/1000
        while time.perf_counter()<until:
            start=time.perf_counter();capture();wait(max(1,round(40-(time.perf_counter()-start)*1000)))
    # Warm up genuine application and interpreter, then capture live interactions.
    window.run_file();deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        wait(30)
        if window.kernel.state=='ready' and 'Аксолотли на месте.' in window.console.output.toPlainText():break
    assert 'Аксолотли на месте.' in window.console.output.toPlainText()
    window.console.input.load_draft('sum(friend.energy for friend in team)');window.console.input.perform_enter(force=True)
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        wait(30)
        if '375' in window.console.output.toPlainText() and window.kernel.state=='ready':break
    assert '375' in window.console.output.toPlainText()
    window.console.input.load_draft('for friend in team:');QTest.keyClick(window.console.input,Qt.Key.Key_Return)
    QTest.keyClicks(window.console.input,'if friend.energy > 50:');QTest.keyClick(window.console.input,Qt.Key.Key_Return)
    assert window.console.input.toPlainText().endswith('\n        ')
    window.git_refresh();window.refresh_git_gutter();wait(500)
    assert editor.git_markers
    capture('workspace.png');animate(350)
    QTest.keyClicks(window.console.input,'print(friend.name)');QTest.keyClick(window.console.input,Qt.Key.Key_Return);animate(250);QTest.keyClick(window.console.input,Qt.Key.Key_Return);animate(850)
    editor.setFocus();window.motion.animate(window.run_button,b'hover',1.,180);animate(200)
    window.run_file();animate(1550)
    window.motion.animate(window.run_button,b'hover',0.,180)
    modes={'Команды':window.commands,'Файлы':[(p.name,'Python',lambda:None) for p in project.glob('*.py')], 'Настройки':[('Внешний вид: тема, границы и тени','',lambda:None),('Редактор: шрифт, отступы и миникарта','',lambda:None),('Анимации: скорость и уменьшение движения','',lambda:None)]}
    p=Palette(window,window.motion,'Палитра команд',window.commands,modes=modes);current_modal=p;p.show();animate(300)
    p.search.setText('сохранить');animate(250);capture('spotlight.png');animate(250)
    p.set_mode('Настройки');animate(300);capture('spotlight-settings.png');p.close();current_modal=None;animate(150);p.deleteLater()
    settings=PreferencesDialog(window,window.data,'motion');current_modal=settings;settings.show();animate(230);settings.preview.preview();animate(450);settings.grab().save(str(target/'motion-settings.png'));settings.close();current_modal=None;settings.deleteLater();animate(100)
    window.tabs.setCurrentIndex(window.tabs.indexOf(editor));window.open_path(project/'palette.py');animate(150)
    window.tabs.tabBar().moveTab(window.tabs.currentIndex(),0);animate(300)
    window.close_tab(window.tabs.currentIndex());animate(450)
    editor.go_to(13,4);animate(300);editor.go_to(23,4);animate(350)
    window.show_dock('console');window.console.input.load_draft('for n in range(4):');QTest.keyClick(window.console.input,Qt.Key.Key_Return);animate(350)
    QTest.keyClicks(window.console.input,'if n % 2 == 0:');QTest.keyClick(window.console.input,Qt.Key.Key_Return);animate(500)
    capture('shell.png')
    dock=window.docks['variables'];header=dock.titleBarWidget();start=header.mapToGlobal(QPoint(60,18));window.dock_drag.begin(dock,header,start)
    point=window.mapToGlobal(QPoint(window.centralWidget().geometry().center().x(),window.height()-65));window.dock_drag.move(point);current_modal=dock;animate(280);capture('docking.png');window.dock_drag.cancel();current_modal=None;animate(250)
    window.console.input.clear();window.shutdown();window.hide();window.deleteLater();wait(100);temp.cleanup()
    if errors:raise RuntimeError(errors)
    for path,image in zip(frames,images_in_memory):image.save(str(path))
    images_in_memory.clear()
    # Timing is captured from actual frames, not a claim of compositor FPS.
    durations=[max(.01,b-a) for a,b in zip(timestamps,timestamps[1:])];durations.append(statistics.median(durations))
    listing=target/'frames.ffconcat';lines=['ffconcat version 1.0']
    for path,duration in zip(frames,durations):lines.extend(["file '"+path.name+"'",f'duration {duration:.6f}'])
    lines.append("file '"+frames[-1].name+"'");listing.write_text('\n'.join(lines)+'\n')
    movie=target/'ExpertIDLE-motion.mp4'
    subprocess.run(['ffmpeg','-y','-hide_banner','-loglevel','error','-f','concat','-safe','0','-i',str(listing),'-vf','scale=1500:980:flags=lanczos','-c:v','libx264','-crf','20','-pix_fmt','yuv420p','-fps_mode','vfr','-movflags','+faststart',str(movie)],check=True)
    from PIL import Image
    images=[]
    for path in frames:
        with Image.open(path) as im:
            im=im.convert('RGB');im.thumbnail((1050,686));images.append(im.copy())
    images[0].save(target/'ExpertIDLE-motion.gif',save_all=True,append_images=images[1:],duration=[max(20,round(v*1000)) for v in durations],loop=0,optimize=False)
    report={'status':'CAPTURED','frames':len(frames),'duration_seconds':sum(durations),'capture_interval_median_ms':statistics.median(durations)*1000,'capture_interval_p95_ms':sorted(durations)[math.ceil(.95*len(durations))-1]*1000,'presented_fps':'NOT_MEASURED','backend':os.environ.get('QT_QPA_PLATFORM'),'computer_use':False,'notes':['Actual QApplication, QTest, local Git repository and live Python interpreter.','Command palette image composites actual parent and dialog surfaces at native positions because offscreen has no window manager.','Video timing follows actual capture timestamps; capture cadence is not display refresh or animation FPS.'],'errors':errors}
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
