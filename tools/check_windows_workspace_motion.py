"""Verify the new workspace interactions in the real Windows Qt application."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from expertidle.documents import Document
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.panes import Palette
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    app=QApplication([])
    assert app.platformName()=='windows'
    apply_style(app)
    result={}

    def save(widget,name):
        assert widget.grab().save(str(args.output/f'{name}.png'))

    def active(owner,prop):
        return (id(owner),prop) in window.motion.active

    def wait_for(predicate):
        deadline=time.monotonic()+1.5
        while not predicate() and time.monotonic()<deadline:QTest.qWait(20)
        assert predicate()

    with tempfile.TemporaryDirectory() as name:
        window=Window(Settings(Path(name)),restore=False,start_kernel=False)
        window.motion.quality='full'
        window.resize(1430,865);window.show();window.activateWindow()
        try:
            QTest.qWait(350)
            source='def greet(name):\n    return f"Hello, {name}!"\n\nprint(greet("ExpertIDLE"))\n'
            editor=window.add_document(Document(text=source,saved_text=source,title='example.py'))
            editor.analysis_timer.stop()
            assert active(window.context_band,b'progress')
            wait_for(lambda:not active(window.context_band,b'progress'))
            assert window.context_band.progress==1. and not active(window.context_band,b'progress')
            assert 'example.py' in window.breadcrumb.text()
            result['workspace_context']='PASS'

            window.state_label.set_state('starting','Запуск Python…')
            assert active(window.state_label,b'phase')
            QTest.qWait(70)
            window.state_label.set_state('ready','Готово')
            assert window.state_label.text()=='Готово' and active(window.state_label,b'phase')
            wait_for(lambda:not active(window.state_label,b'phase'))
            assert window.state_label.phase==1.
            result['session_status']='PASS'

            rail=window.activity_buttons['debug']
            window.show_dock('debug')
            QTest.qWait(42)
            assert rail.isChecked() and active(rail,b'mark')
            wait_for(lambda:not active(rail,b'mark'))
            assert rail.mark==1.
            window.show_dock('variables')
            QTest.qWait(285)
            assert rail.mark==0.
            result['dock_navigation']='PASS'
            save(window,'workspace')

            QTest.keyClick(editor,Qt.Key.Key_F,Qt.KeyboardModifier.ControlModifier)
            QTest.qWait(210)
            find=window.find_bar
            assert find.isVisible()
            find.query.setText('greet')
            QTest.qWait(200)
            assert not hasattr(editor,'action_accent') or editor.action_accent.kind!='find'
            QTest.keyClick(find.query,Qt.Key.Key_Return)
            assert editor.textCursor().selectedText()=='greet'
            assert active(editor.action_accent,b'progress')
            assert not editor.action_accent.match_rect().isEmpty()
            QTest.mouseClick(find.expand_button,Qt.MouseButton.LeftButton)
            assert find.replace_row.isVisible() and active(find._replace_effect,b'opacity')
            QTest.qWait(50)
            save(window,'find-replace')
            wait_for(lambda:not find._replace_effect.isEnabled() and not active(editor.action_accent,b'progress'))
            assert not find._replace_effect.isEnabled()
            assert not active(editor.action_accent,b'progress')
            find.dismiss()
            QTest.qWait(165)
            result['search_match_and_replace']='PASS'

            project=Path(name)/'Проект'
            project.mkdir()
            window.data['recent_projects']=[{'path':str(project),'pinned':False,'last_opened':1}]
            window.show_welcome()
            assert active(window.welcome.intro_band,b'progress')
            assert window.welcome._intro_effect.isEnabled()
            wait_for(lambda:not active(window.welcome.intro_band,b'progress') and not window.welcome._intro_effect.isEnabled())
            window.welcome.change_pin(str(project),True)
            assert active(window.welcome.recent_band,b'progress')
            wait_for(lambda:not active(window.welcome.recent_band,b'progress'))
            assert window.data['recent_projects'][0]['pinned']
            save(window,'welcome')
            window.show_editor()
            result['welcome_enter_recent']='PASS'

            actions=[]
            palette=Palette(window,window.motion,'Палитра команд',window.commands,{
                'Команды':window.commands,
                'Файлы':[('example.py','',lambda:actions.append('open'))],
                'Настройки':[('Внешний вид','Ctrl+,',lambda:None)],
            })
            palette.open()
            assert active(palette.delegate,b'progress')
            wait_for(lambda:not active(palette.delegate,b'progress'))
            QTest.keyClick(palette.search,Qt.Key.Key_Down)
            assert active(palette.delegate,b'focusProgress')
            QTest.qWait(195)
            QTest.keyClick(palette.search,Qt.Key.Key_Tab,Qt.KeyboardModifier.ControlModifier)
            assert palette.mode=='Файлы'
            assert active(palette.mode_strip,b'marker') and active(palette.delegate,b'progress')
            wait_for(lambda:not active(palette.delegate,b'progress') and not active(palette.mode_strip,b'marker'))
            save(palette,'palette-files')
            palette.search.setText('example')
            assert not active(palette.delegate,b'progress')
            QTest.keyClick(palette.search,Qt.Key.Key_Return)
            QTest.qWait(65)
            assert actions==['open']
            result['palette_mode_selection_results']='PASS'

            window.motion.set_reduced(True)
            window.show_welcome()
            window.welcome.change_pin(str(project),False)
            assert not active(window.welcome.intro_band,b'progress')
            assert not active(window.welcome.recent_band,b'progress')
            window.show_editor()
            window.resize(1040,700)
            QTest.qWait(100)
            assert window.file_tools.isHidden()
            assert not window.run_button.geometry().intersects(window.search_button.geometry())
            save(window,'workspace-compact')
            window.apply_preferences({'theme':'Classic Light','reduced_motion':True})
            QTest.qWait(125)
            save(window,'workspace-compact-light')
            result['reduced_motion_compact']='PASS'
        finally:
            window.shutdown()
            window.hide()
    (args.output/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
