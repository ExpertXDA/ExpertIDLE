"""Actual Qt action/motion captures, one fresh process per DPI.
No mockups, Computer Use, desktop capture or Windows execution implied.
"""
from pathlib import Path
import argparse,os,sys,json,tempfile,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.offscreen_display import configure

DEMO='''from dataclasses import dataclass\n\n\n@dataclass\nclass Axolotl:\n    name: str\n    energy: int\n\n\nteam = [\n    Axolotl("Дарк", 140),\n    Axolotl("Искра", 120),\n    Axolotl("Блик", 115),\n]\n\ncolors = {\n    "Голубой": "#79DFFF",\n    "Розовый": "#FF99C8",\n    "Лиловый": "#C8B6FF",\n}\n\nsummary = {member.name: member.energy for member in team}\ntotal = sum(summary.values())\nprint("Команда готова:", ", ".join(summary))\nprint("Суммарная энергия:", total)\n'''

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scale',type=float,default=1);a=ap.parse_args()
    target=ROOT/f'verification/qt9/dpi-{a.scale:g}';target.mkdir(parents=True,exist_ok=True)
    os.environ['QT_SCALE_FACTOR']=str(a.scale);configure(target,a.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QRect,QEvent,QCoreApplication
    from PySide6.QtGui import QPainter,QImage,QColor
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.panes import Palette
    from expertidle.qtui.interactions import feedback
    from tests.test_qt_hotfix_motion import Marker,marker_bounds
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);errors=[];sys.excepthook=lambda k,e,t:errors.append(f'{k.__name__}: {e}')
    tmp=tempfile.TemporaryDirectory();project=Path(tmp.name)/'Project';project.mkdir()
    file=project/'axolotls.py';file.write_text(DEMO,encoding='utf-8');folder=project/'examples';folder.mkdir();(folder/'hello.py').write_text('print("Привет!")\n',encoding='utf-8')
    w=Window(Settings(Path(tmp.name)/'profile'),restore=False);w.resize(1500,960);w.motion.quality='full';w.motion.economy=False
    extras=[];shots=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(pred,ms=10000):
        stop=time.monotonic()+ms/1000
        while not pred() and time.monotonic()<stop:wait(15)
        if not pred():raise AssertionError('Timed out waiting for actual runtime state')
    def shot(name,surfaces=(),controlled=False):
        pix=w.grab();p=QPainter(pix)
        for s in surfaces:
            if isValid(s) and s.isVisible():p.drawPixmap(QPointF(s.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())),s.grab())
        p.end();path=target/(name+'.png');pix.save(str(path));shots.append({'name':name,'size':[pix.width(),pix.height()],'dpr':pix.devicePixelRatio(),'timeline_controlled':controlled})
    def midpoint(controller,prop,ms):
        ani=controller.motion.active.get((id(controller),prop))
        if ani:ani.pause();ani.setCurrentTime(ms)
        return ani
    try:
        w.show();w.set_project(project);e=w.open_path(file);wait(700);w.run_file()
        until(lambda:w.kernel.state=='ready' and '375' in w.console.output.toPlainText())
        until(lambda:e._span_revision==e.revision and bool(e.highlighter.spans));wait(150)
        shot('01-workspace')
        f=w.variable_filter;f.setFocus();wait(25);h=w.action_motion.items[id(f)];an=midpoint(h,b'focusLevel',80)
        shot('02-field-focus',controlled=True)
        if an:an.resume()
        QTest.keyClicks(f,'summary');wait(200);shot('03-filter-variables');f.clear();wait(100)
        idx=w.file_model.index(str(file));w.file_tree.setCurrentIndex(idx);wait(240)
        new=w.file_model.index(str(folder));w.file_tree.setCurrentIndex(new);wait(20)
        view=w.action_motion.items[id(w.file_tree)];an=midpoint(view,b'selection',95);shot('04-selection-travel',controlled=True)
        if an:an.resume()
        w.file_tree.expand(new);wait(100);shot('05-folder-expansion')
        w.file_tree.setCurrentIndex(idx);wait(240);QTest.mouseMove(w.file_tree.viewport(),w.file_tree.visualRect(idx).center());wait(60);shot('06-row-hover')
        e.go_to(18);wait(50);an=midpoint(e.action_accent,b'progress',220);shot('07-navigation-feedback',controlled=True)
        if an:an.resume()
        w.save_editor(e);wait(40);an=midpoint(e.action_accent,b'progress',220);shot('08-save-feedback',controlled=True)
        if an:an.resume()
        # Native scrollbar input remains live while only the visual accent moves.
        e.verticalScrollBar().setValue(min(4,e.verticalScrollBar().maximum()));wait(70);shot('09-scroll-feedback')
        prefs=PreferencesDialog(w,w.data,'motion');extras.append(prefs);prefs.show();wait(400)
        shot('10-motion-settings',[prefs]);prefs.checks['interaction_animations'].setChecked(False);wait(200);shot('11-action-effects-disabled',[prefs]);prefs.reject();wait(200)
        palette=Palette(w,w.motion,'Палитра команд',w.commands);extras.append(palette);palette.show();wait(450);palette.items.setCurrentRow(2)
        shot('12-command-palette',[palette]);palette.reject();wait(180)
        dock=w.docks['project']
        for _ in range(4):dock.setFloating(True);wait(15);dock.setFloating(False);wait(15)
        w.apply_layout('studio');wait(400);shot('13-redock-regression')
        marker=Marker(dock);marker.setGeometry(22,62,14,12);marker.show();marker.raise_();w.motion.set_reduced(True)
        wait(40);image=w.grab().toImage();pt=marker.mapTo(w,QPoint());ratio=w.devicePixelRatioF();bounds=marker_bounds(image)
        # Compare to the same Qt rasterizer rather than Python's round-to-even
        # at half pixels. This remains exact: no tolerance for a second copy.
        reference=QImage(image.size(),QImage.Format.Format_ARGB32_Premultiplied)
        reference.setDevicePixelRatio(ratio);reference.fill(Qt.GlobalColor.transparent)
        rp=QPainter(reference);rp.fillRect(QRect(pt,marker.size()),QColor(13,246,86));rp.end()
        expected=marker_bounds(reference)
        if bounds!=expected:raise AssertionError(('duplicate/shifted marker',bounds,expected))
        marker.hide();marker.deleteLater();w.motion.set_reduced(False)
        w.apply_preferences({'reduced_motion':True});wait(80);shot('14-reduced-motion')
        if errors:raise AssertionError(errors)
        report={'status':'CAPTURED','scale':a.scale,'shots':shots,'errors':errors,'actual_python_output':'375','redock_marker':'PASS','marker_bounds':bounds,'expected_marker':expected,'windows':'NOT_RUN','computer_use':False}
    finally:
        for obj in extras:
            if isValid(obj):obj.close();obj.deleteLater()
        w.shutdown();w.hide();w.deleteLater();wait(60);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);tmp.cleanup()
    (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({'scale':a.scale,'shots':len(shots),'status':'CAPTURED'}))
if __name__=='__main__':
    try:main()
    except BaseException:
        import traceback
        traceback.print_exc()
        raise
