"""Real qt.11 windows at six DPRs. App-only captures, never desktop/DWM."""
from pathlib import Path
import argparse,os,sys,json,tempfile,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.offscreen_display import configure
from tools.visual_interactions import DEMO

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--scale',type=float,default=1);args=parser.parse_args()
    directory=ROOT/f'verification/qt11/dpi-{args.scale:g}';directory.mkdir(parents=True,exist_ok=True)
    os.environ['QT_QPA_PLATFORM']='offscreen';os.environ['QT_SCALE_FACTOR']=str(args.scale);configure(directory,args.scale)
    from PySide6.QtCore import Qt,QPoint,QPointF,QCoreApplication,QEvent
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from expertidle.storage import Settings
    from expertidle.qtui.design import apply_style,app_icon
    from expertidle.qtui.window import Window
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.onboarding import OnboardingDialog
    from expertidle.qtui.personalization import ThemeEditor
    from expertidle.qtui.about_dialog import AboutDialog
    from expertidle.qtui.help_dialog import HelpDialog
    from expertidle.qtui.panes import Palette
    from expertidle.visual_settings import theme_names,color_profile
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon());errors=[];sys.excepthook=lambda k,e,t:errors.append(k.__name__+': '+str(e))
    temp=tempfile.TemporaryDirectory();base=Path(temp.name);project=base/'Проект';project.mkdir();file=project/'axolotls.py';file.write_text(DEMO,encoding='utf-8')
    window=Window(Settings(base/'profile'),restore=False);window.resize(1500,960);extras=[];shots=[]
    def wait(ms):QTest.qWait(ms);app.processEvents()
    def until(predicate,ms=12000):
        end=time.monotonic()+ms/1000
        while not predicate() and time.monotonic()<end:wait(15)
        if not predicate():raise AssertionError('Missing actual runtime result')
    def shot(name,surfaces=()):
        pix=window.grab();p=QPainter(pix)
        for obj in surfaces:
            if isValid(obj) and obj.isVisible():p.drawPixmap(QPointF(obj.mapToGlobal(QPoint())-window.mapToGlobal(QPoint())),obj.grab())
        p.end();pix.save(str(directory/(name+'.png')));shots.append({'name':name,'width':pix.width(),'height':pix.height(),'dpr':pix.devicePixelRatio(),'surface_composition':'own Qt surfaces at their actual coordinates'})
    def display(dialog):
        extras.append(dialog);dialog.move(window.mapToGlobal(QPoint(max(10,(window.width()-dialog.width())//2),max(10,(window.height()-dialog.height())//2))));dialog.show();wait(420);return dialog
    def close(dialog):dialog.reject();wait(180)
    try:
        window.show();window.set_project(project);editor=window.open_path(file);wait(250);window.run_file();until(lambda:window.kernel.state=='ready' and '375' in window.console.output.toPlainText());until(lambda:editor._span_revision==editor.revision and bool(editor.highlighter.spans));wait(250)
        initial=editor.toPlainText()
        for index,name in enumerate(theme_names()):
            window.apply_preferences({'theme':name});wait(170);assert editor.toPlainText()==initial
            shot(f'{index+1:02d}-theme-'+name.lower().replace(' ','-'))
        window.apply_preferences({'theme':'Expert Night'});wait(180)
        first=display(OnboardingDialog(Settings(base/'fresh'),window));shot('11-first-run-defaults',[first]);first.themes.setCurrentRow(theme_names().index('Classic Light'));first.animation_buttons['Minimum'].setChecked(True);wait(160);shot('12-first-run-alternative',[first]);close(first)
        about=display(AboutDialog(window));shot('13-about-approved-icon',[about]);close(about)
        helper=display(HelpDialog(window));helper.topics.setCurrentRow(1);wait(90);shot('14-offline-help',[helper]);close(helper)
        prefs=display(PreferencesDialog(window,window.data));shot('15-appearance-settings',[prefs]);prefs.navigation.setCurrentRow(prefs.page_keys.index('motion'));wait(300)
        scroll=prefs.pages.currentWidget();scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum());wait(200);shot('16-animation-editor',[prefs]);close(prefs)
        colors=display(ThemeEditor(window,'Моя тема',color_profile('Expert Night')));colors.search.setText('syntax');wait(100)
        for i in range(colors.items.count()):
            if colors.items.item(i).data(Qt.ItemDataRole.UserRole)=='syntax.keyword':colors.items.setCurrentRow(i);break
        colors.set_color('#79DFFF');wait(120);shot('17-color-editor',[colors]);close(colors)
        palette=display(Palette(window,window.motion,'Палитра команд',window.commands));palette.search.setText('справ');wait(150);shot('18-command-palette',[palette]);close(palette)
        window.apply_preferences({'theme':'Classic Light'});wait(160);about=display(AboutDialog(window));shot('19-light-about',[about]);close(about)
        window.resize(1060,720);wait(180);shot('20-compact-light');window.resize(1500,960);window.apply_preferences({'theme':'Expert Night','reduced_motion':True});wait(140);shot('21-reduced-motion')
        assert not errors,errors
        report={'status':'CAPTURED','scale':args.scale,'shots':shots,'errors':errors,'python_stdout':'375','unchanged_editor_text':True,'source_artwork':'assets/approved-icon.png','windows_dwm':'NOT_RUN','computer_use':False}
    finally:
        for obj in extras:
            if isValid(obj):obj.close();obj.deleteLater()
        window.shutdown();window.hide();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);wait(80);temp.cleanup()
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'status':'CAPTURED','scale':args.scale,'shots':len(shots)}))
if __name__=='__main__':main()
