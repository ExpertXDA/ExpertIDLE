"""Capture real opt-in code actions with isolated profiles; no user-code execution."""
from __future__ import annotations
import argparse,json,os,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--scale',type=float,default=1)
    parser.add_argument('--theme',default='Expert Night');parser.add_argument('--motion',choices=('reduced','ultra'),default='reduced')
    parser.add_argument('--backend',choices=('offscreen','windows'),default='offscreen')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM=args.backend,QT_SCALE_FACTOR=str(args.scale))
    from tools.offscreen_display import configure,configure_fonts
    if args.backend=='offscreen':configure(args.output)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QCoreApplication,QEvent,QPoint
    from PySide6.QtTest import QTest
    app=QApplication([]);fonts=configure_fonts()
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    apply_style(app);errors=[]
    def hook(kind,value,tb):
        import traceback
        errors.append(''.join(traceback.format_exception(kind,value,tb)))
    sys.excepthook=hook
    def until(predicate):
        end=time.monotonic()+12
        while not predicate() and time.monotonic()<end:QTest.qWait(20)
        if not predicate():raise RuntimeError('Capture did not reach its expected UI state: '+str(errors))
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE context capture ') as directory:
        settings=Settings(Path(directory)/'profile');settings.data.update(theme=args.theme,reduced_motion=args.motion=='reduced',interpreter=sys.executable)
        window=Window(settings,restore=False);window.resize(1460,960);window.show();window.window_transition.settle()
        captures=[]
        def capture(widget,name):
            # Let real Ultra animation finish naturally; no runtime overrides.
            QTest.qWait(1600);path=args.output/(name+'.png');widget.grab().save(str(path));captures.append(path.name)
        try:
            editor=window.add_document(Document(text='from math import sqrt, sin\n\ndef calculate():\n    значение = sqrt(81)\n    return значение\n\nprint(calculate())\n'))
            editor.go_to(1,0);controller=window.code_actions();idle=controller.manager.stats()
            controller.show();dialog=next(d for d in controller.dialogs if d.active);until(lambda:not dialog.pending)
            if not dialog.actions:raise RuntimeError('Missing unused import proposal')
            capture(dialog,'quick-fix');dialog.reject();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            editor.go_to(4,6);controller.show(usages=True);dialog=next(d for d in controller.dialogs if d.active);until(lambda:not dialog.pending)
            capture(dialog,'usages');dialog.reject();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            window.activateWindow();editor.setFocus();editor.selectAll();controller.selection_changed(editor)
            until(lambda:controller.bar is not None and controller.bar.isVisible());capture(window,'selection')
            bar=controller.bar;point=bar.mapToGlobal(QPoint(0,0));screen=editor.screen().availableGeometry()
            geometry={'position':[point.x(),point.y()],'size':[bar.width(),bar.height()],
                'within_screen':screen.contains(bar.mapToGlobal(bar.rect().topLeft())) and screen.contains(bar.mapToGlobal(bar.rect().bottomRight())),
                'native_window':bar.isWindow(),'editor_retains_focus':editor.hasFocus()}
            controller.hide_bar();editor.go_to(4,6);controller.show();dialog=next(d for d in controller.dialogs if d.active);until(lambda:not dialog.pending)
            from unittest.mock import patch
            with patch('expertidle.qtui.code_actions.QInputDialog.getText',return_value=('результат',True)):dialog.rename()
            until(lambda:not dialog.pending)
            if not any(value['kind']=='rename' for value in dialog.actions):raise RuntimeError('Missing rename proposal')
            capture(dialog,'rename')
            report={'backend':app.platformName(),'scale':args.scale,'theme':args.theme,'motion':args.motion,'dpr':window.devicePixelRatioF(),
                'fonts':fonts,'captures':captures,'capture_wait_floor_ms':1600,'bar':geometry,'idle_manager':idle,
                'kernel_started':window.kernel.process is not None,'qt_errors':errors,'source_launch':True,
                'dwm_first_frame':'NOT_RUN','presented_fps':'NOT_MEASURED','idle_rss_cpu':'NOT_MEASURED'}
            (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            if errors or report['kernel_started'] or geometry['native_window'] or not geometry['editor_retains_focus'] or not geometry['within_screen']:raise RuntimeError(str(report))
        finally:
            window.shutdown();window.hide();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
    print(json.dumps({'output':str(args.output),'captures':len(captures),'backend':app.platformName()}));return 0

if __name__=='__main__':raise SystemExit(main())
