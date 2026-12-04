"""Automated app-only evidence for navigation and live filesystem animations."""
from pathlib import Path
import argparse, os, sys, json, tempfile, time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--scale',type=float,default=1.)
    parser.add_argument('--video',action='store_true');args=parser.parse_args()
    directory=ROOT/f'verification/qt13/dpi-{args.scale:g}';directory.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR=str(args.scale))
    from tools.offscreen_display import configure
    configure(directory,args.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QCoreApplication,QEvent,QPersistentModelIndex,QModelIndex
    from PySide6.QtGui import QPainter,QTextCursor
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,app_icon,Button
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.project_tree import ProjectTreeView
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    errors=[];sys.excepthook=lambda k,e,t:errors.append(k.__name__+': '+str(e))
    temp=tempfile.TemporaryDirectory();base=Path(temp.name);w=Window(Settings(base/'profile'),restore=False)
    w.resize(1500,960);shots=[];frames=[];images=[];extras=[];checks=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(test,timeout=15000):
        end=time.monotonic()+timeout/1000
        while not test() and time.monotonic()<end:wait(12)
        if not test():raise AssertionError('Live runtime did not reach expected state')
    def composite(surfaces=()):
        pix=w.grab();p=QPainter(pix)
        for d in surfaces:
            if isValid(d) and d.isVisible():p.drawPixmap(QPointF(d.mapToGlobal(QPoint())-w.mapToGlobal(QPoint())),d.grab())
        p.end();return pix
    def shot(name,surfaces=(),controlled=False):
        pix=composite(surfaces);pix.save(str(directory/(name+'.png')))
        shots.append({'name':name,'width':pix.width(),'height':pix.height(),'dpr':pix.devicePixelRatio(),
                      'timeline_controlled':controlled,'capture':'actual own Qt surfaces'})
    def click(key,delay=320):
        QTest.mouseClick(w.activity_buttons[key],Qt.MouseButton.LeftButton);wait(delay)
    def record(ms,surfaces=()):
        end=time.perf_counter()+ms/1000
        while time.perf_counter()<end:
            start=time.perf_counter();wait(1);pix=composite(surfaces);now=time.perf_counter()
            images.append(pix.toImage());frames.append({'timestamp':now})
            wait(max(1,round(40-(time.perf_counter()-start)*1000)))
    source='''# ExpertIDLE · live workspace\nfrom dataclasses import dataclass\n\n@dataclass\nclass Axolotl:\n    name: str\n    energy: int\n\nteam = [Axolotl("Azure", 120),\n        Axolotl("Rose", 140),\n        Axolotl("Lilac", 115)]\n\nfor pet in team:\n    print(f"{pet.name}: {pet.energy}")\n\ntotal = sum(pet.energy for pet in team)\nprint("Total:", total)\n'''
    try:
        project=base/'Personal Edition';project.mkdir();(project/'main.py').write_text(source,encoding='utf-8')
        for name in ('canvas.py','settings.py','theme.py'):(project/name).write_text('# Local project\n')
        (project/'README.md').write_text('ExpertIDLE · real filesystem test\n')
        folder=project/'effects';folder.mkdir()
        for n in range(12):(folder/f'effect_{n:02d}.py').write_text(f'value = {n}\n')
        w.show();w.set_project(project);e=w.open_path(project/'main.py');w.run_file()
        until(lambda:w.kernel.state=='ready' and 'Total: 375' in w.console.output.toPlainText())
        until(lambda:e._span_revision==e.revision and bool(e.highlighter.spans));wait(700)
        v=w.file_tree;m=w.file_model;a=w.action_motion.items[id(v)]
        until(lambda:m.rowCount(v.rootIndex())==6)
        w.console.input.setPlainText('for pet in team:\n    if pet.energy > 120:\n        print(pet.name)')
        draft=w.console.input.toPlainText();identity=id(w.variables)
        w.show_dock('variables');wait(300);shot('01-workspace-variables')
        assert len([b for b in w.findChildren(Button) if b.glyph=='settings'])==1
        checks.append('Exactly one settings button, distinct variables and debugger actions')
        click('debug',30)
        effect=w.docks['debug'].widget().graphicsEffect();animation=w.motion.active.get((id(effect),b'progress'))
        if animation:animation.pause();animation.setCurrentTime(animation.duration()//2)
        shot('02-debug-opening',controlled=True);w.pane_motion.finish();shot('03-debug-selected')
        assert w.dock_navigation.exposed('debug') and not w.dock_navigation.exposed('variables') and w.debug is None
        click('variables');shot('04-variables-selected')
        assert w.dock_navigation.exposed('variables') and id(w.variables)==identity
        checks.append('Button switches do not start debug or recreate variables')
        idx=m.index(str(project/'main.py'));v.setCurrentIndex(idx);wait(230)
        selected=QPersistentModelIndex(v.currentIndex());shot('05-before-file-insertion')
        for n in range(6):(project/f'added_{n:02d}.py').write_text('value = 1\n')
        until(lambda:m.rowCount(v.rootIndex())==12);wait(100);v.scrollTo(v.currentIndex());wait(40)
        until(lambda:a.selection==a.row_rect(v.currentIndex()))
        assert QModelIndex(selected)==v.currentIndex();shot('06-after-file-insertion')
        checks.append('New files sorted above current file preserve item identity and aligned accent')
        for n in range(600):(project/f'generated_{n:04d}.py').write_text(f'index = {n}\n')
        until(lambda:m.rowCount(v.rootIndex())==612);v.verticalScrollBar().setValue(10);wait(400)
        shot('07-large-directory-live-scroll')
        v.scrollTo(m.index(str(project/'main.py')));wait(120);until(lambda:a.selection==a.row_rect(v.currentIndex()))
        shot('08-selection-after-directory-growth')
        assert m.fileName(v.currentIndex())=='main.py';assert len(v.row_motion.rows)<=64
        assert a.geometry()==v.viewport().rect()
        assert a.mapToGlobal(QPoint())==v.viewport().mapToGlobal(QPoint())
        # Actual-pixel check: the outline must change pixels only at the
        # selected row, not at a cached/double-scrolled position.
        from PIL import Image, ImageChops
        from PySide6.QtGui import QImage
        def image_of(pix):
            image=pix.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            return Image.frombytes('RGBA',(image.width(),image.height()),bytes(image.constBits()),'raw','RGBA',image.bytesPerLine())
        on=v.viewport().grab();a.hide();off=v.viewport().grab();a.show()
        bbox=ImageChops.difference(image_of(on),image_of(off)).convert('RGB').getbbox()
        target=a.row_rect(v.currentIndex()).adjusted(-4,-4,4,4);dpr=on.devicePixelRatio()
        assert bbox is not None, 'No visible selection outline'
        assert bbox[0]>=target.left()*dpr-1 and bbox[1]>=target.top()*dpr-1, (bbox,target)
        assert bbox[2]<=target.right()*dpr+1 and bbox[3]<=target.bottom()*dpr+1, (bbox,target)
        checks.append({'pixel_outline_bounds':bbox,'logical_row':target.getRect(),'overlay_origin':(a.x(),a.y()),'dpr':dpr})
        checks.append('612 root entries, immediate scrolling, bounded decoration <=64 rows')
        for n in range(600):(project/f'generated_{n:04d}.py').unlink()
        until(lambda:m.rowCount(v.rootIndex())==12);wait(160)
        shot('09-after-files-removed');assert m.fileName(v.currentIndex())=='main.py'
        branch=m.index(str(folder));v.scrollTo(branch);wait(50);v.expand(branch)
        until(lambda:m.rowCount(branch)==12);wait(40)
        # Settle loading first; collapse/expand is a real user action, not fake rows.
        v.collapse(branch);wait(40);v.expand(branch);wait(25)
        anim=w.motion.active.get((id(v.row_motion),b'progress'))
        if anim:anim.pause();anim.setCurrentTime(anim.duration()//2)
        shot('10-live-branch-reveal',controlled=True)
        if anim:anim.resume()
        wait(330);shot('11-branch-settled')
        dock=w.docks['project']
        for _ in range(8):dock.setFloating(True);wait(15);dock.setFloating(False);wait(15)
        wait(300);shot('12-after-eight-redocks')
        assert len(dock.findChildren(ProjectTreeView))==1 and dock.graphicsEffect() is None
        assert not dock.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        checks.append('Eight float/redock cycles: one live tree, no whole-dock effect or translucent child flag')
        w.resize(1000,700);wait(300);shot('13-compact-one-settings-button')
        assert w.settings_button.isVisible();w.resize(1500,960);wait(150)
        prefs=PreferencesDialog(w,w.data,'motion');extras.append(prefs)
        prefs.move(w.mapToGlobal(QPoint(250,100)));prefs.show();wait(400)
        prefs.effect_combo.setCurrentIndex(prefs.effect_combo.findData('project_tree'))
        prefs.pages.currentWidget().verticalScrollBar().setValue(prefs.pages.currentWidget().verticalScrollBar().maximum());wait(100)
        shot('14-project-tree-motion-control',[prefs]);prefs.reject();wait(400)
        w.apply_preferences({'theme':'Classic Light'});wait(330);shot('15-light-navigation-and-tree')
        w.apply_preferences({'theme':'Expert Night','reduced_motion':True});wait(100)
        v.collapse(branch);v.expand(branch);shot('16-reduced-motion-live-tree')
        assert not v.row_motion.rows;w.apply_preferences({'reduced_motion':False});wait(250)
        assert w.console.input.toPlainText()==draft
        checks.append('Console draft, buffers and theme remain intact; reduced motion has no row decoration')
        if args.video:
            # New live timeline; static midpoint captures above are not used for video.
            w.resize(1280,840);wait(300);w.show_dock('variables');wait(300);record(350)
            click('debug',0);record(550);click('variables',0);record(550)
            v.scrollTo(branch);wait(120);v.collapse(branch);record(300);v.expand(branch);record(650)
            v.setCurrentIndex(m.index(str(project/'main.py')));record(350)
            for n in range(5):(project/f'animation_{n:02d}.py').write_text('ready = True\n')
            record(800);v.scrollTo(v.currentIndex());record(350)
            for n in range(5):(project/f'animation_{n:02d}.py').unlink()
            record(650)
            click('debug',0);record(450);w.docks['debug'].hide();record(300);w.show_dock('debug');record(550)
            click('variables',0);record(600)
        assert not errors,errors
        report={'status':'CAPTURED','scale':args.scale,'shots':shots,'frames':frames,'errors':errors,'checks':checks,
                'stdout':'Total: 375','max_root_files':612,'redocks':8,'computer_use':False,
                'windows_native':'NOT_RUN','presented_fps':'NOT_MEASURED'}
    finally:
        for d in extras:
            if isValid(d):d.hide();d.deleteLater()
        w.shutdown();w.hide();w.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(70);temp.cleanup()
    if images:
        (directory/'frames').mkdir(exist_ok=True)
        for n,image in enumerate(images):
            path=directory/'frames'/f'{n:04d}.png';image.save(str(path));frames[n]['file']=str(path)
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'scale':args.scale,'shots':len(shots),'frames':len(frames),'errors':errors}))
if __name__=='__main__':main()
