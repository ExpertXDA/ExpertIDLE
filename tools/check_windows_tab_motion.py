"""Verify file-tab transitions in the real Windows Qt editor."""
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
        window.resize(1360,820)
        for dock in window.docks.values():
            dock.hide()
        window.show()
        window.activateWindow()
        bar=window.tabs.tabBar()
        stack=window.workspace_stack
        window.motion.quality='full'
        row_height=bar.tabSizeHint(0).height()

        def capture(label):
            image=stack.grab(QRect(0,0,stack.width(),row_height))
            assert image.save(str(args.output/f'{label}.png'))
            return image.toImage()

        def add(title):
            editor=window.add_document(Document(text='pass\n',saved_text='pass\n',title=title))
            editor.analysis_timer.stop()
            return editor

        def click_close(editor):
            index=window.tabs.indexOf(editor)
            button=bar.tabButton(index,QTabBar.ButtonPosition.RightSide)
            assert button is not None and button.isVisibleTo(window)
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            assert window.tabs.indexOf(editor)==-1

        try:
            QTest.qWait(360)
            initial=window.editor()
            add('palette_demo.py')
            middle=add('hello.py')
            right=add('Без имени 1.py')
            assert bar._opening_identity==right.model.identity
            QTest.qWait(70)
            assert 0<bar.reflow<1
            capture('01-opening')
            QTest.qWait(300)
            assert bar._opening_identity is None

            old=bar.visual_rect(right.model.identity,window.tabs.indexOf(right))
            capture('02-before-close')
            click_close(middle)
            ghost=bar._dismissal
            assert ghost and ghost.isVisible() and ghost.entry['identity']==middle.model.identity
            QTest.qWait(95)
            assert 0<ghost.progress<1
            capture('03-middle-closing')
            QTest.qWait(85)
            live=bar.visual_rect(right.model.identity,window.tabs.indexOf(right))
            assert bar.tabRect(window.tabs.indexOf(right)).x()<live.x()<old.x(), (live,old)
            capture('04-reflow')
            QTest.qWait(220)
            assert bar._dismissal is None and bar.reflow==1.
            result['middle_tab']='PASS'

            old=bar.tabRect(window.tabs.indexOf(right))
            click_close(right)
            QTest.qWait(95)
            assert bar._dismissal is not None and 0<bar._dismissal.progress<1
            capture('05-right-closing')
            QTest.qWait(300)
            assert bar._dismissal is None
            final=capture('06-after-close')
            origin=bar.mapTo(stack,QPoint())
            sample=QRect(old).translated(origin).intersected(QRect(0,0,stack.width(),bar.height()))
            assert sample.width()>30
            ratio=final.devicePixelRatio()
            for x in range(sample.left()+10,sample.right()-10):
                for y in range(sample.top()+28,sample.bottom()):
                    color=final.pixelColor(round(x*ratio),round(y*ratio))
                    assert not (color.blue()>140 and color.red()>95), (x,y,color.name())
            result['right_tab_no_orphan_accent']='PASS'

            for editor in window.editors():
                if editor is not initial:
                    click_close(editor)
            click_close(initial)
            assert stack.currentWidget() is window.welcome
            ghost=bar._dismissal
            QTest.qWait(100)
            assert ghost is not None and ghost.isVisible() and 0<ghost.progress<1
            point=ghost.geometry().center()
            disappearing=capture('07-last-closing')
            QTest.qWait(350)
            assert bar._dismissal is None
            welcome=capture('08-welcome')
            ratio=welcome.devicePixelRatio()
            assert disappearing.pixelColor(round(point.x()*ratio),round(point.y()*ratio))!=welcome.pixelColor(round(point.x()*ratio),round(point.y()*ratio))
            result['last_tab']='PASS'

            from expertidle.visual_settings import animation_preset
            window.motion.configure({'animation_preset':'Minimum','animation_effects':animation_preset('Minimum')})
            editor=add('keyboard.py')
            QTest.keyClick(editor,Qt.Key.Key_W,Qt.KeyboardModifier.ControlModifier)
            assert window.tabs.indexOf(editor)==-1 and bar._dismissal is not None
            QTest.qWait(240)
            assert bar._dismissal is None
            result['keyboard_minimum']='PASS'

            window.motion.set_reduced(True)
            editor=add('reduced.py')
            assert bar._opening_identity is None
            click_close(editor)
            assert bar._dismissal is None and bar.reflow==1.
            result['reduced_motion']='PASS'
        finally:
            window.shutdown()
            window.hide()
    (args.output/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
