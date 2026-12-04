"""Capture actual snippet dialogs and field selections in an isolated Qt profile."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--scale',type=float,default=1)
    parser.add_argument('--theme',default='Expert Night');parser.add_argument('--width',type=int,default=1030)
    parser.add_argument('--backend',choices=('offscreen','windows'),default='offscreen')
    parser.add_argument('--motion',choices=('reduced','ultra'),default='reduced')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    os.environ['QT_QPA_PLATFORM']=args.backend;os.environ['QT_SCALE_FACTOR']=str(args.scale)
    from tools.offscreen_display import configure,configure_fonts
    if args.backend=='offscreen':configure(args.output)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QCoreApplication,QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QTextCursor
    app=QApplication([]);fonts=configure_fonts()
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.snippets_dialog import EditSnippet
    from expertidle.snippets import builtins
    apply_style(app)
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE snippet capture ') as directory:
        root=Path(directory);settings=Settings(root/'profile')
        settings.data.update(theme=args.theme,reduced_motion=args.motion=='reduced',interpreter=sys.executable)
        window=Window(settings,restore=False);window.resize(1460,960);window.show();window.window_transition.settle()
        edit=None
        try:
            editor=window.new_file();editor.setPlainText('# Шаблон — текст, а не запуск программы\n\n')
            editor.moveCursor(QTextCursor.MoveOperation.End)
            main=next(item for item in builtins() if item['id']=='main');editor.insert_snippet(main)
            QTest.qWait(200);window.grab().save(str(args.output/'fields.png'))
            editor.end_snippet();editor.moveCursor(QTextCursor.MoveOperation.End)
            window.show_snippets();library=window.snippet_dialog;library.resize(args.width,760)
            QTest.qWait(250);library.grab().save(str(args.output/'library.png'))
            buttons={key:{'width':button.width(),'text_width':button.fontMetrics().horizontalAdvance(button.text()),
                          'height':button.height(),'enabled':button.isEnabled()} for key,button in library.controls.items()}
            value=dict(main,id='user-main',source='user',title='Мой main · точка входа')
            edit=EditSnippet(window,library.store,value);edit.resize(args.width,760);edit.show();QTest.qWait(250)
            edit.grab().save(str(args.output/'edit-user.png'))
            from PySide6.QtWidgets import QScrollArea
            edit.findChild(QScrollArea).ensureWidgetVisible(edit.default_editor);QTest.qWait(50)
            edit.grab().save(str(args.output/'edit-fields.png'));edit.reject();edit.hide()
            report={'backend':app.platformName(),'scale':args.scale,'theme':args.theme,'motion':args.motion,
                'dpr':library.devicePixelRatioF(),'fonts':fonts,'dialog_logical_size':[library.width(),library.height()],
                'buttons':buttons,'kernel_started':window.kernel.process is not None,
                'version_probe_started':library.manager is not None,'motion_after_last_capture':len(window.motion.active),
                'idle_benchmark':'NOT_RUN',
                'captures':['fields.png','library.png','edit-user.png','edit-fields.png'],'source_launch':True,
                'dwm_first_frame':'NOT_RUN','presented_fps':'NOT_MEASURED'}
            (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({'output':str(args.output),'captures':4,'backend':app.platformName()}))
        finally:
            if edit is not None:edit.hide();edit.deleteLater()
            window.shutdown();window.hide();window.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
    return 0


if __name__=='__main__':raise SystemExit(main())
