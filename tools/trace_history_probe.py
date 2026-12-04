"""Capture real recording/replay UI using an isolated trusted fixture."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--theme',default='Expert Night');parser.add_argument('--scale',type=float,default=1.)
    parser.add_argument('--motion',choices=('ultra','reduced'),default='reduced');parser.add_argument('--backend',default='offscreen')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM=args.backend,QT_SCALE_FACTOR=str(args.scale))
    from tools.offscreen_display import configure,configure_fonts
    if args.backend=='offscreen':configure(args.output,args.scale)
    from PySide6.QtCore import QEventLoop,QTimer,QCoreApplication,QEvent
    from PySide6.QtWidgets import QApplication
    from expertidle.storage import Settings
    from expertidle.documents import Document
    from expertidle.qtui.window import Window
    app=QApplication([]);fonts=configure_fonts();errors=[]
    sys.excepthook=lambda kind,error,tb:(errors.append(str(error)),sys.__excepthook__(kind,error,tb))
    def wait(ms):
        loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
    def until(predicate):
        end=time.monotonic()+20
        while not predicate() and time.monotonic()<end:wait(20)
        if not predicate():raise RuntimeError('Trace UI did not settle: '+str(errors))
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE trace visual ') as directory:
        root=Path(directory);settings=Settings(root/'profile');settings.data.update(theme=args.theme,reduced_motion=args.motion=='reduced',motion_quality='full')
        window=Window(settings,restore=False,start_kernel=False);window.resize(1460,960);window.show();window.interpreter=sys.executable
        source='def bubble_sort(values):\n    data = list(values)\n    for end in range(len(data) - 1, 0, -1):\n        for index in range(end):\n            if data[index] > data[index + 1]:\n                data[index], data[index + 1] = data[index + 1], data[index]\n    return data\n\nresult = bubble_sort([8, 3, 5, 1])\nprint("Результат:", result)\n'
        path=root/'bubble_sort.py';path.write_text(source,encoding='utf-8');editor=window.add_document(Document.load(path))
        window.record_execution();controller=window._trace_history;wait(1600)
        controller.dialog.grab().save(str(args.output/'launch.png'))
        controller.dialog.run();until(lambda:controller.model.count>0 and not controller.running)
        controller.panel.select(20);until(lambda:controller.view is not None and controller.view['index']==20);wait(1600)
        window.grab().save(str(args.output/'history.png'));controller.panel.grab().save(str(args.output/'panel.png'))
        controller.source();until(lambda:controller.snapshot_dialog is not None);wait(1600)
        controller.snapshot_dialog.grab().save(str(args.output/'source.png'))
        assert window.data['theme']==args.theme
        from expertidle.qtui.theme_runtime import T
        report={'theme':args.theme,'effective_theme':window.data['theme'],'text_color':T('base.white'),'motion':args.motion,'dpr':window.devicePixelRatioF(),'backend':app.platformName(),
            'fonts':fonts,'count':controller.model.count,'selected':controller.view['index'],'page_cache':len(controller.model.pages),
            'kernel_started':window.kernel.process is not None,'variable_count':controller.panel.values.topLevelItemCount(),
            'variables_viewport_height':controller.panel.values.viewport().height(),
            'captures':['launch.png','history.png','panel.png','source.png'],'errors':errors}
        window.shutdown();window.hide();window.deleteLater();wait(80);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        if errors:raise RuntimeError(str(errors))
        (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return 0


if __name__=='__main__':raise SystemExit(main())
