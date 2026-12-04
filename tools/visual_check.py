"""Scripted real Qt captures at six DPI factors. No Computer Use and no mockups.
PNG and GIF files are created only after a real Qt application has started.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def case(scale):
    from tools.offscreen_display import configure
    configure(ROOT/"verification/local",float(scale))
    from PySide6.QtCore import Qt,QPoint,QEvent,QTimer,QPointF
    from PySide6.QtGui import QTextCursor,QPainter
    from PySide6.QtWidgets import QApplication,QWidget
    from PySide6.QtTest import QTest
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.qtui.panes import Palette
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.update_dialog import UpdateDialog
    from tests.test_distribution import package
    from expertidle import __version__
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication([]);apply_style(app)
    target=ROOT/'verification'/'local'/f'visual-{scale}';target.mkdir(parents=True,exist_ok=True)
    report={'requested_scale':scale,'platform':platform.platform(),'steps':[],'qt_status':'RUNNING','computer_use':False}
    errors=[];sys.excepthook=lambda kind,error,tb:errors.append(f'{kind.__name__}: {error}')
    def wait(ms=100):QTest.qWait(ms);app.processEvents()
    def shot(widget,name,modal=None):
        filename=target/(name+'.png');pix=widget.grab()
        if modal:
            # Offscreen Qt has no window manager. Composite two actual captured
            # native Qt surfaces in their real on-screen positions, not a mockup.
            painter=QPainter(pix)
            for surface in (modal if isinstance(modal,(list,tuple)) else [modal]):
                point=surface.mapToGlobal(QPoint(0,0))-widget.mapToGlobal(QPoint(0,0))
                painter.drawPixmap(QPointF(point),surface.grab())
            painter.end()
        if pix.isNull() or not pix.save(str(filename)):raise RuntimeError('Screenshot failed: '+name)
        report['steps'].append({'id':name,'file':filename.name,'status':'CAPTURED','capture_kind':'qt-surface-composite' if modal else 'widget-grab','pixels':[pix.width(),pix.height()],'dpr':pix.devicePixelRatio()})
    temp=tempfile.TemporaryDirectory();directory=Path(temp.name);window=None
    try:
        project=directory/'Axolotl Lab';project.mkdir()
        source=project/'visual_demo.py'
        source.write_text('import time\n\ncolors = ["#79DFFF", "#FF99C8", "#C8B6FF"]\nresults = {}\nfor i, color in enumerate(colors):\n    results[color] = i + 1\n    print(color, i + 1)\n    time.sleep(0.1)\nprint("Qt workspace ready")\n',encoding='utf-8')
        window=Window(Settings(directory/'config'),restore=False,start_kernel=False);window.resize(1500,960);window.show();wait(400)
        window.set_project(project,save=False);editor=window.open_path(source);wait(650);shot(window,'01-workspace')
        window.run_file();deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            wait(30)
            if window.kernel.state=='ready' and window.variables.topLevelItemCount():break
        if window.kernel.state!='ready':raise RuntimeError('Python did not finish')
        shot(window,'02-execution-variables')
        window.variable_filter.setText('results');wait(100);shot(window,'20-variable-filter');window.variable_filter.clear()
        palette=Palette(window,window.motion,'Палитра команд',window.commands);palette.show();wait(230);palette.search.setText('сохранить');wait();shot(window,'03-command-palette',palette);palette.close()
        completion_editor=window.add_document(Document(text='values = []\nvalues.ap',title='completion.py'))
        completion_editor.moveCursor(QTextCursor.MoveOperation.End);window.request_analysis(completion_editor,'complete')
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and not completion_editor.completion.isVisible():wait(40)
        if not completion_editor.completion.isVisible():raise RuntimeError('Jedi completion popup did not appear')
        shot(completion_editor.completion,'04-completion-popup');completion_editor.completion.hide()
        bad=window.add_document(Document(text='def broken(:\n    return 42\n',title='diagnostics.py'));wait(1000);window.show_dock('problems');shot(window,'05-diagnostics')
        window.tabs.setCurrentWidget(editor);window.toggle_breakpoint(editor,6);window.start_debug();deadline=time.monotonic()+10
        while time.monotonic()<deadline and window.debug_frame is None:wait(40)
        if window.debug_frame is None:raise RuntimeError('Debugger did not pause')
        shot(window,'06-debug-paused');window.stop_all()
        window.docks['variables'].setFloating(True);wait(200);shot(window.docks['variables'],'07-floating-panel');window.docks['variables'].setFloating(False);window.apply_layout('studio')
        window.resize(1000,700);wait(200);shot(window,'08-compact');window.resize(1500,960);wait(150)
        window.motion.set_reduced(True);window.run_button.set_busy(True);wait(100);shot(window,'09-reduced-motion');window.run_button.set_busy(False);window.motion.set_reduced(False)
        window.show_dock('console');window.console.set_state('offline');window.console.input.load_draft('for number in range(5):\n    if number % 2 == 0:\n        ');wait(140);shot(window,'10-shell-autoindent')
        window.console.input.history_model.add('for n in range(3):\n    print(n)')
        window.console.input.history_model.add('sum(range(10))')
        history=Palette(window,window.motion,'История команд',[(v.split('\n')[0],v,lambda:None) for v in window.console.input.history]);history.show();wait(300);shot(window,'11-shell-history',history);history.close()
        def capture_settings():
            dialog=app.activeModalWidget()
            try:
                if dialog is None:raise RuntimeError('Preferences dialog did not open')
                shot(window,'12-settings',dialog)
            except Exception as exc:errors.append(str(exc))
            finally:
                if dialog:dialog.reject()
        QTimer.singleShot(350,capture_settings);window.preferences();wait(100)
        window.tabs.setCurrentWidget(editor);editor.go_to(6,4);wait(250);shot(window,'13-code-focus')
        prefs=PreferencesDialog(window,window.data,'motion');prefs.show();wait(260);prefs.preview.preview();wait(120);shot(prefs,'14-motion-settings');prefs.close();prefs.deleteLater()
        prefs=PreferencesDialog(window,window.data,'editor');prefs.show();wait(240);shot(prefs,'23-editor-settings');prefs.close();prefs.deleteLater()
        modes={'Команды':window.commands,'Файлы':[(str(source.relative_to(project)),'Python',lambda:None)],
               'Настройки':[('Внешний вид: тема, границы и тени','',lambda:None),('Редактор: шрифт, отступы и миникарта','',lambda:None),('Анимации: скорость и уменьшение движения','',lambda:None)]}
        p=Palette(window,window.motion,'Палитра команд',window.commands,modes=modes);p.show();p.set_mode('Файлы');wait(270);shot(window,'15-palette-files',p)
        p.set_mode('Настройки');wait(230);shot(window,'16-palette-settings',p);p.close();p.deleteLater()
        dock=window.docks['variables'];dock.show();dock.raise_();wait(100);header=dock.titleBarWidget();start=header.mapToGlobal(QPoint(60,18))
        window.dock_drag.begin(dock,header,start);point=window.mapToGlobal(QPoint(window.centralWidget().geometry().center().x(),window.height()-65));window.dock_drag.move(point);wait(130)
        if not window.dock_preview.isVisible():raise RuntimeError('Dock target preview did not appear')
        shot(window,'17-dock-preview',dock);window.dock_drag.cancel();wait(220)
        window.tabs.setCurrentWidget(editor);bar=window.tabs.tabBar();bar.moveTab(window.tabs.indexOf(editor),max(1,bar.count()-1));wait(60);shot(window,'18-tabs-in-motion');wait(260)
        # A real, temporary Git repository. No user repository or index is touched.
        def git(*args):subprocess.run(['git',*args],cwd=project,check=True,capture_output=True)
        git('init','-b','main');git('-c','user.name=ExpertIDLE test','-c','user.email=test@localhost','add','.')
        git('-c','user.name=ExpertIDLE test','-c','user.email=test@localhost','commit','-m','Visual baseline')
        text=editor.toPlainText().replace('results[color] = i + 1','results[color] = (i + 1) * 10')+'print("Новая строка")\n'
        editor.setPlainText(text);window.git_refresh();wait(350);window.refresh_git_gutter();deadline=time.monotonic()+8;retry=0.
        # Status refresh and the edit-triggered gutter request can cross in the
        # worker queue. Resubmit the same read-only calculation after the
        # previous identity leaves the in-flight set; never declare a visual
        # failure merely because the first response belonged to the old repo.
        while time.monotonic()<deadline and not editor.git_markers:
            wait(40)
            if editor.model.identity not in window._gutter_inflight and time.monotonic()>=retry:
                window.refresh_git_gutter();retry=time.monotonic()+.45
        if not editor.git_markers:
            import traceback as _traceback
            frame=sys._current_frames().get(window.git.thread.ident)
            report['git_debug']={'project':str(window.project),'path':str(editor.model.file.path),'revision':editor.revision,
                                 'inflight':list(window._gutter_inflight),'resubmit':window._gutter_resubmit,
                                 'last_error':window._last_error,'worker_alive':window.git.thread.is_alive(),
                                 'source_changed':editor.toPlainText()!=source.read_text(encoding='utf-8'),
                                 'poll_active':window.poll_timer.isActive(),'task_queue':window.git.tasks.qsize(),
                                 'event_queue':window.git.events.qsize(),'qt_errors':list(errors),
                                 'worker_stack':_traceback.format_stack(frame) if frame is not None else []}
            raise RuntimeError('Actual Git gutter result did not arrive')
        editor.go_to(6,4);wait(250);shot(window,'19-git-gutter');report['git_marks']={str(k):v for k,v in editor.git_markers.items()}
        window.show_dock('terminal');wait(150);shot(window,'21-terminal-idle');window.show_dock('console')
        # Capture the real Qt confirmation UI, never start this inert package.
        fixture=directory/'update-fixture';package(fixture,version=__version__)
        old_profile=os.environ.get('EXPERTIDLE_CONFIG_DIR');os.environ['EXPERTIDLE_CONFIG_DIR']=str(directory/'updater-profile')
        try:
            dialog=UpdateDialog(fixture,directory/'install',Path(sys.executable));dialog.show();wait(200);shot(dialog,'22-update-confirmation');dialog.close();dialog.deleteLater()
        finally:
            if old_profile is None:os.environ.pop('EXPERTIDLE_CONFIG_DIR',None)
            else:os.environ['EXPERTIDLE_CONFIG_DIR']=old_profile
        report['update_capture_scope']='Actual Qt confirmation window using an inert verified fixture. No installer worker, dependency installation, Windows activation or launcher was executed.'
        # qt.5 workbench surfaces. All images come from live Qt widgets.
        window.tabs.setCurrentWidget(editor);window.show_find(True);window.find_text.setText('color');window.find_bar.refresh();window.find_bar.navigate();wait(250)
        if not editor._search_ranges:raise RuntimeError('Search highlighting missing')
        shot(window,'24-inline-search')
        window.resize(1000,700);wait(260);shot(window,'25-compact-search');window.resize(1500,960);wait(120)
        window.find_bar.regex.setChecked(True);window.find_text.setText('[');window.find_bar.refresh();deadline=time.monotonic()+5
        while time.monotonic()<deadline and window.find_bar.pending is not None:wait(30)
        if not window.find_bar.info.isVisible():raise RuntimeError('Invalid regex feedback missing')
        shot(window,'26-search-error');window.find_bar.regex.setChecked(False);window.find_bar.dismiss();wait(220)
        menu=window.menuBar().actions()[1].menu();menu.popup(window.mapToGlobal(QPoint(85,25)));wait(60);menu.setActiveAction(menu.actions()[3]);menu.highlight(menu.actions()[3]);wait(50);shot(window,'27-motion-menu',menu);menu.close();wait(150)
        window.message('Совпадения найдены. Исходный файл не изменён.');wait(250);shot(window,'28-notification');window.notifications.clear()
        window.show_history();history=window.history_dialog;deadline=time.monotonic()+6
        while time.monotonic()<deadline and (not history.list.count() or history.diff.toPlainText().startswith('Загрузка')):wait(40)
        if not history.list.count():raise RuntimeError('Actual Git history did not load')
        wait(200);shot(window,'29-git-history',history);history.close()
        # Explicit UI-only formatting fixture. No third-party formatter is claimed.
        from expertidle.qtui.review import FormatPreview
        preview=FormatPreview(window,editor,{'tool':'тест предпросмотра','text':editor.toPlainText().replace('i + 1','i + 2')})
        preview.show();wait(240);shot(preview,'30-format-preview-ui-only');preview.reject();preview.deleteLater()
        report['formatter_capture_scope']='UI-only known before/after fixture; external Ruff/Black execution is separately probed and may be BLOCKED.'
        # qt.6: genuine alpha materials, preserved native font/combo views and
        # event-driven live background. Only app-owned surfaces are captured.
        window.apply_preferences({'glass_enabled':True,'glass_density':.65});wait(220)
        shot(window,'31-material-low-density')
        window.apply_preferences({'glass_density':1.});wait(180);shot(window,'32-material-opaque')
        window.apply_preferences({'glass_enabled':False});wait(180);shot(window,'33-material-disabled')
        window.apply_preferences({'glass_enabled':True,'glass_density':.82});wait(200)
        prefs=PreferencesDialog(window,window.data,'appearance');prefs.show();wait(400)
        prefs.glass_density.setValue(70);wait(220);shot(window,'34-material-preferences',prefs)
        prefs.navigation.setCurrentRow(1);wait(280)
        prefs.font_combo.showPopup();wait(350);popup=QWidget.window(prefs.font_combo.view())
        shot(window,'35-font-preview-popup',[prefs,popup]);prefs.font_combo.hidePopup();wait(180)
        prefs.navigation.setCurrentRow(2);wait(280);prefs.quality.showPopup();wait(300)
        popup=QWidget.window(prefs.quality.view());shot(window,'36-effects-popup',[prefs,popup])
        prefs.quality.hidePopup();prefs.reject();prefs.deleteLater();wait(230)
        p=Palette(window,window.motion,'Палитра команд',window.commands);p.show();wait(450)
        shot(window,'37-live-backdrop-before',p);before=p._dimmer.refresh_count
        window.console.output.append('\nНовый вывод Python под открытой палитрой\n'*6);wait(350)
        if p._dimmer.refresh_count<=before:raise RuntimeError('Backdrop did not update on actual content change')
        shot(window,'38-live-backdrop-after',p)
        report['live_backdrop']={'before_refreshes':before,'after_refreshes':p._dimmer.refresh_count,'source':'own application only','desktop_capture':False}
        p.close();p.deleteLater();wait(200)
        bar=window.tabs.tabBar();window.motion.quality='full';bar.moveTab(0,bar.count()-1)
        wait(45);shot(window,'39-vector-tab-reflow');wait(300)
        prefs=PreferencesDialog(window,window.data,'appearance');prefs.show();wait(450)
        shot(window,'40-native-material-options',prefs)
        prefs.backdrop.showPopup();wait(250)
        shot(window,'41-native-material-list',[prefs,QWidget.window(prefs.backdrop.view())])
        prefs.backdrop.hidePopup();prefs.backdrop.setCurrentIndex(2);wait(200)
        shot(window,'42-native-mica-choice',prefs)
        prefs.reject();prefs.deleteLater();wait(200)
        window.apply_preferences({'windows_backdrop':'off'});wait(250)
        shot(window,'43-explicit-native-off')
        report['native_backdrop']=window._native_backdrop.result.to_dict()
        report['materials_scope']='Real Qt alpha/controls. Native DWM integration is present but these offscreen captures do not execute Windows APIs or show desktop glass.'
        report['device_pixel_ratio']=window.devicePixelRatioF()
        report['virtual_screen']=[app.primaryScreen().size().width(),app.primaryScreen().size().height()]
        report['qt_backend']=app.platformName()
        if errors:raise RuntimeError('; '.join(errors))
        report['qt_status']='CAPTURED';report['quality_review']='NOT_RUN: requires review of generated real images'
    except BaseException as exc:
        import traceback
        report.update(qt_status='FAIL',error=f'{type(exc).__name__}: {exc}',traceback=traceback.format_exc())
    finally:
        if window:window.shutdown();window.hide();window.deleteLater();wait(100)
        temp.cleanup();(target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return 0 if report['qt_status']=='CAPTURED' else 1


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--case');args=parser.parse_args()
    directory=ROOT/'verification'/'local';directory.mkdir(parents=True,exist_ok=True)
    if importlib.util.find_spec('PySide6') is None:
        report={'status':'BLOCKED','reason':'PySide6 unavailable. No GUI was started and no screenshots were generated.','computer_use':False}
        (directory/'visual-blocked.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(report['reason']);return 2
    if args.case:return case(args.case)
    results=[]
    for scale in ['1','1.25','1.5','1.75','2','2.5']:
        env=os.environ.copy();env['QT_SCALE_FACTOR']=scale
        try:
            process=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--case',scale],env=env,cwd=ROOT,timeout=120,capture_output=True,text=True,encoding='utf-8',errors='replace')
            results.append({'scale':scale,'exit_code':process.returncode,'stdout':process.stdout,'stderr':process.stderr})
        except subprocess.TimeoutExpired:results.append({'scale':scale,'status':'FAIL','error':'120 s timeout'})
    (directory/'visual-suite.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8');print('Artifacts:',directory)
    return 0 if all(r.get('exit_code')==0 for r in results) else 1

if __name__=='__main__':raise SystemExit(main())
