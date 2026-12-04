"""Verify first paint and Win32 stacking for built-in dialogs, using an isolated profile."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--verify',action='store_true')
    parser.add_argument('--source',type=Path,default=ROOT)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(args.source.resolve()))

    from PySide6.QtCore import QEvent,QObject,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QDialog,QLabel,QVBoxLayout
    from expertidle.native_windows import enable_dpi_awareness
    from expertidle.qtui.about_dialog import AboutDialog
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.surface_motion import Dismissal
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    enable_dpi_awareness()
    app=QApplication([])
    assert app.platformName()=='windows'
    apply_style(app)
    user=ctypes.WinDLL('user32')
    visible=user.IsWindowVisible
    visible.argtypes=(wintypes.HWND,)
    above=user.GetWindow
    above.argtypes=(wintypes.HWND,wintypes.UINT)
    above.restype=wintypes.HWND
    reports={}
    original_paint=Dismissal.paintEvent
    original_present=getattr(Dismissal,'present_first_frame',None)
    with tempfile.TemporaryDirectory() as name:
        window=Window(Settings(Path(name)),restore=False,start_kernel=False)
        window.resize(1150,770)
        window.show()
        window.activateWindow()
        QTest.qWait(350)

        def verify_dialog(label,dialog,close):
            QTest.qWait(390)
            assert dialog.isVisible()
            hwnd=int(dialog.winId())
            before=dialog.grab()
            assert before.save(str(args.output/f'{label}-before.png'))
            events=[]
            frames=[]
            first_image=[]
            start=time.perf_counter()

            class Observer(QObject):
                def eventFilter(self,obj,event):
                    if obj is dialog and event.type() in (QEvent.Type.Close,QEvent.Type.Hide):
                        events.append((event.type().name,bool(visible(hwnd)),time.perf_counter()))
                    return False

            def observe(ghost,submission):
                if ghost.owner!=id(dialog):return
                handle=int(ghost.winId())
                frames.append({'ms':round((time.perf_counter()-start)*1000,1),
                               'source_visible':bool(visible(hwnd)),
                               'below_source':above(handle,3)==hwnd,
                               'submission':submission,
                               'progress':round(ghost.progress,3)})
                if not first_image and ghost.image is not None:
                    first_image.append(ghost.image)

            def observe_paint(ghost,event):
                original_paint(ghost,event)
                observe(ghost,'widget')

            def observe_present(ghost):
                original_present(ghost)
                observe(ghost,'backing_store')

            observer=Observer()
            app.installEventFilter(observer)
            try:
                present_probe=patch.object(Dismissal,'present_first_frame',observe_present) if original_present else nullcontext()
                with patch.object(Dismissal,'paintEvent',observe_paint), present_probe:
                    start=time.perf_counter()
                    close()
                    assert not dialog.isVisible()
                    QTest.qWait(85)
                    ghost=next(g for g in window.surface_transitions.ghosts if g.owner==id(dialog) and not g.finished)
                    assert ghost.grab().save(str(args.output/f'{label}-during.png'))
                    QTest.qWait(330)
                    assert all(g.finished or g.owner!=id(dialog) for g in window.surface_transitions.ghosts)
            finally:
                app.removeEventFilter(observer)
            assert frames and first_image
            assert first_image[0].save(str(args.output/f'{label}-first-source.png'))
            color_before=before.toImage()
            color_source=first_image[0].toImage()
            deltas=[]
            for x in (100,132,180,215,246,280):
                for y in (16,20,23,26):
                    colors=[image.pixelColor(round(x*image.devicePixelRatio()),round(y*image.devicePixelRatio()))
                            for image in (color_before,color_source)]
                    deltas.append(max(abs(a-b) for a,b in zip(colors[0].getRgb(),colors[1].getRgb())))
            ready=any(frame['source_visible'] and frame['below_source'] and frame['progress']==0.
                      and frame['submission']=='backing_store'
                      for frame in frames)
            report={'events':[(event,native,round((ts-start)*1000,1)) for event,native,ts in events],
                    'painted_below_original_before_hide':ready,'initial_header_channel_delta':max(deltas),
                    'first_frames':frames[:6]}
            reports[label]=report
            if args.verify:
                assert ready, (label,report)
                assert max(deltas)<=9, (label,report)

        try:
            window.show_help()
            help_window=window._help_dialog
            verify_dialog('help',help_window,
                          lambda:QTest.mouseClick(help_window._expert_chrome.close_button,Qt.MouseButton.LeftButton))
            preferences=PreferencesDialog(window,window.data)
            preferences.open()
            verify_dialog('settings',preferences,lambda:QTest.keyClick(preferences,Qt.Key.Key_Escape))
            about=AboutDialog(window)
            about.open()
            verify_dialog('about',about,about.close)
            if args.verify:
                class VetoDialog(QDialog):
                    def closeEvent(self,event):
                        event.ignore()

                veto=VetoDialog(window)
                QVBoxLayout(veto).addWidget(QLabel('Проверка отмены закрытия'))
                veto.show()
                QTest.qWait(350)
                assert not veto.close()
                QTest.qWait(65)
                assert veto.isVisible()
                assert all(g.finished or g.owner!=id(veto) for g in window.surface_transitions.ghosts)
                veto.hide()
                QTest.qWait(320)
                reports['cancelled_close']='PASS'

                window.show_help()
                QTest.qWait(350)
                help_window.topics.setCurrentRow(1)
                QTest.qWait(65)
                assert 0<help_window.topics.mark<1
                assert help_window._article_effect.isEnabled()
                assert help_window.grab().save(str(args.output/'help-new-motion.png'))
                QTest.qWait(230)
                assert help_window.topics.mark==1. and not help_window._article_effect.isEnabled()
                help_window.search.setText('zz-no-topic-123')
                assert help_window.pages.currentWidget() is help_window.empty
                help_window.search.clear()
                assert help_window.pages.currentWidget() is help_window.browser
                assert help_window.grab().save(str(args.output/'help-refined.png'))
                window.motion.set_reduced(True)
                help_window.topics.setCurrentRow(2)
                assert help_window.topics.mark==1. and not help_window._article_effect.isEnabled()
                help_window.reject()
                QTest.qWait(40)
                assert all(g.finished for g in window.surface_transitions.ghosts)
                reports['help_topic_motion_search_reduced']='PASS'
        finally:
            window.shutdown()
            window.hide()
    (args.output/'report.json').write_text(json.dumps(reports,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(reports,indent=2))


if __name__=='__main__':
    main()
