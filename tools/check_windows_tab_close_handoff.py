"""Compare the first Windows Qt paint when closing an inactive or active file."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--verify',action='store_true')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)

    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QTabBar
    from expertidle.documents import Document
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    app=QApplication([])
    assert app.platformName()=='windows'
    apply_style(app)
    result={}
    with tempfile.TemporaryDirectory() as name:
        window=Window(Settings(Path(name)),restore=False,start_kernel=False)
        window.resize(1170,780)
        for dock in window.docks.values():
            dock.hide()
        window.show()
        window.activateWindow()
        bar=window.tabs.tabBar()
        stack=window.workspace_stack
        window.motion.quality='full'

        def capture(label):
            pixmap=stack.grab(QRect(0,0,min(820,stack.width()),42))
            assert pixmap.save(str(args.output/f'{label}.png'))
            return pixmap.toImage()

        def click_close(editor):
            index=window.tabs.indexOf(editor)
            button=bar.tabButton(index,QTabBar.ButtonPosition.RightSide)
            assert button and button.isVisibleTo(window)
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            assert window.tabs.indexOf(editor)==-1

        def brightness(image,rect):
            ratio=image.devicePixelRatio()
            colors=[image.pixelColor(round(x*ratio),round(y*ratio))
                    for x in range(rect.x(),rect.right()+1)
                    for y in range(rect.y(),rect.bottom()+1)]
            return round(sum(c.red()+c.green()+c.blue() for c in colors)/(3*len(colors)),2)

        try:
            for title in ('background.py','active.py'):
                editor=window.add_document(Document(text='pass\n',saved_text='pass\n',title=title))
                editor.analysis_timer.stop()
            background=window.tabs.widget(window.tabs.count()-2)
            active=window.editor()
            QTest.qWait(390)
            QTest.mouseMove(active.viewport(),QPoint(200,150))
            QTest.qWait(140)

            old=bar.tabRect(window.tabs.indexOf(background)).translated(bar.mapTo(stack,QPoint()))
            swatch=QRect(old.x()+9,old.y()+7,25,4)
            before=capture('01-inactive-before')
            click_close(background)
            handoff=capture('02-inactive-first')
            blank_before=brightness(before,swatch)
            blank_after=brightness(handoff,swatch)
            result['inactive_plate_brightness_delta']=round(blank_after-blank_before,2)
            QTest.qWait(380)

            old=bar.tabRect(window.tabs.indexOf(active)).translated(bar.mapTo(stack,QPoint()))
            accent=QRect(old.x()+old.width()//3,old.y()+39,old.width()//3,1)
            before=capture('03-active-before')
            previous_effects=window.pane_motion.started
            click_close(active)
            handoff=capture('04-active-first')
            result['active_accent_brightness_delta']=round(brightness(handoff,accent)-brightness(before,accent),2)
            result['incoming_page_effects']=window.pane_motion.started-previous_effects
            ghost=bar._dismissal
            QTest.qWait(95)
            assert ghost and ghost.isVisible() and 0<ghost.progress<1
            middle=capture('05-active-during')
            result['transition_frame_changes']=middle!=handoff
            QTest.qWait(320)
            assert bar._dismissal is None
            end=capture('06-active-after')
            patch=QRect(old.x()+9,old.y()+16,25,4)
            result['departing_tab_visible_during']=brightness(middle,patch)-brightness(end,patch)>5

            click_close(window.editor())
            assert window.workspace_stack.currentWidget() is window.welcome
            assert window.welcome.actions['new'].isEnabled()
            QTest.qWait(90)
            assert bar._dismissal and bar._dismissal.isVisible()
            capture('07-last-tab-during')
            QTest.qWait(320)
            assert bar._dismissal is None
            result['last_tab_handoff']='PASS'
            if args.verify:
                assert abs(result['inactive_plate_brightness_delta'])<5, result
                assert abs(result['active_accent_brightness_delta'])<8, result
                assert result['incoming_page_effects']==0, result
                assert result['transition_frame_changes'], result
                assert result['departing_tab_visible_during'], result
        finally:
            window.shutdown()
            window.hide()
    (args.output/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
