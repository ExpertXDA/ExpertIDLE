"""Capture real qt.7 visual surfaces and transitions; no Computer Use.

The background is always ExpertIDLE's own widget tree. Modal surfaces are
composited at actual coordinates because Qt offscreen has no desktop compositor.
"""
from pathlib import Path
import json, os, sys, subprocess, statistics, math, tempfile, time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.showcase_qt4 import SOURCE
from tools.offscreen_display import configure
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style
from expertidle.qtui.window import Window
from expertidle.qtui.panes import Palette
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.storage import Settings
from expertidle.documents import Document


def main():
    target=ROOT/'verification/qt7/showcase';target.mkdir(parents=True,exist_ok=True)
    configure(target,float(os.environ.get('QT_SCALE_FACTOR','1')))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);errors=[]
    sys.excepthook=lambda kind,exc,tb:errors.append(kind.__name__+': '+str(exc))
    temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE-qt7-showcase-');root=Path(temp.name)
    project=root/'Axolotl Lab';project.mkdir();source=project/'main.py';source.write_text(SOURCE,encoding='utf-8')
    palette_file=project/'palette.py';palette_file.write_text('CYAN = "#79DFFF"\nPINK = "#FF99C8"\nLILAC = "#C8B6FF"\n',encoding='utf-8')
    w=Window(Settings(root/'profile'),restore=False);w.resize(1500,980);w.show();w.set_project(project,save=False)
    e=w.open_path(source);pfile=w.open_path(palette_file);w.tabs.setCurrentWidget(e)
    w.resizeDocks([w.docks['project'],w.docks['variables']],[210,300],Qt.Orientation.Horizontal)
    w.resizeDocks([w.docks['console']],[260],Qt.Orientation.Vertical)
    # Pin quality only for the demonstration, not a performance claim.
    w.motion.quality='full'
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(predicate,timeout=10):
        stop=time.monotonic()+timeout
        while time.monotonic()<stop:
            wait(20)
            if predicate():return
        raise RuntimeError('Showcase condition timed out')
    frames=[];times=[];images=[];floating=[]
    def capture(name=None):
        pix=w.grab();painter=QPainter(pix)
        for widget in floating:
            if widget.isVisible():
                point=widget.mapToGlobal(QPoint(0,0))-w.mapToGlobal(QPoint(0,0))
                painter.drawPixmap(QPointF(point),widget.grab())
        painter.end()
        if name:pix.save(str(target/name))
        else:
            frames.append(target/f'frame-{len(frames):04}.png');images.append(pix.toImage());times.append(time.perf_counter())
    def animate(ms):
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            start=time.perf_counter();wait(1);capture();wait(max(1,round(42-(time.perf_counter()-start)*1000)))
    try:
        wait(1600);w.run_file();until(lambda:w.kernel.state=='ready' and 'Аксолотли на месте.' in w.console.output.toPlainText())
        w.console.input.load_draft('sum(friend.energy for friend in team)');w.console.input.perform_enter(force=True)
        until(lambda:w.kernel.state=='ready' and '300' in w.console.output.toPlainText())
        for i in range(w.variables.topLevelItemCount()):
            item=w.variables.topLevelItem(i)
            if item.text(0)=='team':w.variables.expandItem(item)
        e.go_to(14,8);wait(600)
        w.console.input.load_draft('for friend in team:');QTest.keyClick(w.console.input,Qt.Key.Key_Return)
        QTest.keyClicks(w.console.input,'if friend.energy > 50:');QTest.keyClick(w.console.input,Qt.Key.Key_Return)
        assert w.console.input.toPlainText().endswith('\n        ')
        capture('workspace.png');animate(320)
        bar=w.tabs.tabBar();bar.moveTab(0,1);animate(330);bar.moveTab(1,0);animate(330)
        w.tabs.setCurrentWidget(pfile);animate(250);w.tabs.setCurrentWidget(e);animate(250)
        note=w.add_document(Document(text='',title='notes.py'));animate(230)
        w.close_tab(w.tabs.indexOf(note));animate(300)
        menu=w.menuBar().actions()[1].menu();floating[:]=[menu]
        menu.popup(w.mapToGlobal(QPoint(85,25)));animate(250)
        for action in [menu.actions()[3],menu.actions()[7]]:
            menu.setActiveAction(action);menu.highlight(action);animate(170)
        capture('menu.png');menu.close();floating.clear();animate(220)
        # Start real Python output, then open palette over the running shell.
        w.console.input.load_draft('for n in range(5):\n    print("Обновление фона", n + 1)\n    sleep(0.3)\n')
        w.console.input.perform_enter(force=True)
        palette=Palette(w,w.motion,'Палитра команд',w.commands);floating[:]=[palette];palette.show();animate(400)
        before=palette._dimmer.refresh_count;capture('spotlight-before.png');animate(850)
        capture('spotlight.png');after=palette._dimmer.refresh_count
        if after<=before:raise RuntimeError('Expected live Python output to refresh the palette backdrop')
        palette.search.setText('настройки');animate(240);palette.close();floating.clear();animate(230)
        until(lambda:w.kernel.state=='ready');palette.deleteLater()
        prefs=PreferencesDialog(w,w.data,'appearance');floating[:]=[prefs];prefs.show();animate(400)
        prefs.glass_density.setValue(65);animate(280);capture('settings.png')
        prefs.backdrop.showPopup();floating.append(QWidget.window(prefs.backdrop.view()));animate(280)
        capture('material-options.png');prefs.backdrop.hidePopup();floating[:]=[prefs]
        prefs.backdrop.setCurrentIndex(2);animate(250)
        prefs.navigation.setCurrentRow(2);animate(300);prefs.quality.showPopup();floating.append(QWidget.window(prefs.quality.view()));animate(300)
        capture('effects-popup.png');prefs.quality.hidePopup();floating[:]=[prefs];animate(180)
        prefs.navigation.setCurrentRow(1);animate(300);prefs.font_combo.showPopup();floating.append(QWidget.window(prefs.font_combo.view()));animate(300)
        capture('font-popup.png');prefs.font_combo.hidePopup();floating[:]=[prefs];animate(170)
        prefs.reject();floating.clear();animate(230);prefs.deleteLater()
        w.apply_preferences({'glass_density':.65});animate(250);capture('glass-low.png')
        w.apply_preferences({'glass_density':1.});animate(250);capture('glass-dense.png')
        w.apply_preferences({'glass_enabled':False});animate(220);capture('glass-disabled.png')
        w.apply_preferences({'glass_enabled':True,'glass_density':.82});animate(250)
        w.show_dock('variables');dock=w.docks['variables'];header=dock.titleBarWidget()
        start=header.mapToGlobal(QPoint(65,18));w.dock_drag.begin(dock,header,start);floating[:]=[dock]
        for point in [QPoint(w.width()-75,240),QPoint(w.width()//2,w.height()-70)]:
            w.dock_drag.move(w.mapToGlobal(point));animate(300)
        capture('dock.png');w.dock_drag.cancel();floating.clear();animate(300)
        w.motion.set_reduced(True);p=Palette(w,w.motion,'Палитра команд',w.commands);floating[:]=[p];p.show();wait(250)
        capture('reduced-motion.png');p.close();p.deleteLater();floating.clear();w.motion.set_reduced(False)
        w.console.input.load_draft('for friend in team:\n    if friend.energy > 50:\n        ');wait(400)
        capture('workspace-final.png');animate(300)
    finally:
        w.shutdown();w.hide();w.deleteLater();wait(120);temp.cleanup()
    if errors:raise RuntimeError('; '.join(errors))
    for path,image in zip(frames,images):image.save(str(path))
    images.clear()
    durations=[max(.01,b-a) for a,b in zip(times,times[1:])];durations.append(statistics.median(durations))
    listing=target/'frames.ffconcat';lines=['ffconcat version 1.0']
    for path,duration in zip(frames,durations):lines.extend(["file '"+path.name+"'",f'duration {duration:.6f}'])
    lines.append("file '"+frames[-1].name+"'");listing.write_text('\n'.join(lines)+'\n')
    subprocess.run(['ffmpeg','-y','-hide_banner','-loglevel','error','-f','concat','-safe','0','-i',str(listing),'-c:v','libx264','-preset','veryfast','-threads','2','-crf','20','-pix_fmt','yuv420p','-fps_mode','vfr','-movflags','+faststart',str(target/'ExpertIDLE-motion.mp4')],check=True)
    from PIL import Image
    gif=[]
    for path in frames:
        with Image.open(path) as image:
            thumb=image.convert('RGB');thumb.thumbnail((1050,686));gif.append(thumb.quantize(colors=96,method=Image.Quantize.FASTOCTREE))
    gif[0].save(target/'ExpertIDLE-motion.gif',save_all=True,append_images=gif[1:],duration=[max(20,round(d*1000)) for d in durations],loop=0,optimize=False)
    report={'status':'CAPTURED','frames':len(frames),'duration_seconds':sum(durations),'capture_interval_median_ms':statistics.median(durations)*1000,'capture_interval_p95_ms':sorted(durations)[math.ceil(.95*len(durations))-1]*1000,'presented_fps':'NOT_MEASURED','backend':app.platformName(),'computer_use':False,'errors':errors,'live_backdrop_refresh_before':before,'live_backdrop_refresh_after':after,'notes':['Real QApplication/QTest and actual Python output.','Floating surfaces captured at their actual coordinates, not invented UI.','Only background materials are translucent; native-scale foreground rendering.','Closing surfaces use a bounded input-transparent snapshot; opening and tab reflow use live rendering.','Full motion quality used for demonstration; capture intervals are not display FPS.','Native Acrylic/Mica backend is implemented but this offscreen capture does not execute it or demonstrate desktop glass.']}
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
