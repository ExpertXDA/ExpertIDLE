"""Capture an actual Qt workspace and scripted interactions, without Computer Use."""
from __future__ import annotations
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    from PySide6.QtCore import Qt,QPoint
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.panes import Palette
    from expertidle.storage import Settings
    target=ROOT/'verification/qt2/showcase';target.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);apply_style(app);errors=[]
    old=sys.excepthook;sys.excepthook=lambda kind,error,tb:errors.append(f'{kind.__name__}: {error}')
    def wait(ms):QTest.qWait(ms);app.processEvents()
    source='''"""Маленький пример для знакомства с ExpertIDLE."""
from dataclasses import dataclass


@dataclass
class Palette:
    name: str
    colors: list[str]


def describe(palette: Palette) -> dict:
    """Поставьте точку останова и нажмите Ctrl+F5."""
    return {
        "name": palette.name,
        "colors": palette.colors,
        "count": len(palette.colors),
    }


expert = Palette(
    "Expert Night",
    ["#79DFFF", "#FF99C8", "#C8B6FF"],
)
summary = describe(expert)
print(f"Палитра {summary['name']}: {summary['count']} цвета")
for color in summary["colors"]:
    print(f"  → {color}")
'''
    w=None
    with tempfile.TemporaryDirectory(prefix='expertidle-showcase-') as temp:
        base=Path(temp);project=base/'Moonlight Lab';project.mkdir()
        (project/'main.py').write_text(source,encoding='utf-8')
        (project/'README.md').write_text('# Moonlight Lab\n\nНебольшой пример Python.\n\nF5: запустить файл.\nCtrl+F5: начать отладку.\nShift+Enter: выполнить выделение.\n',encoding='utf-8')
        settings=Settings(base/'profile');settings.data['font_size']=13
        w=Window(settings,restore=False);w.resize(1600,1040);w.show();wait(300)
        w.set_project(project,save=False)
        editor=w.open_path(project/'main.py');readme=w.open_path(project/'README.md');w.tabs.setCurrentWidget(editor)
        w.run_file();deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            wait(50)
            if w.kernel.state=='ready' and w.variables.topLevelItemCount():break
        assert w.kernel.state=='ready','Python did not complete'
        assert 'Expert Night' in w.console.output.toPlainText(),'Missing real Python output'
        for i in range(w.variables.topLevelItemCount()):
            item=w.variables.topLevelItem(i)
            if item.text(0)=='summary':item.setExpanded(True)
        wait(350)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and editor._span_revision!=editor.revision:wait(50)
        assert editor._span_revision==editor.revision,'Syntax analysis did not arrive'
        assert editor.highlighter.spans,'No syntax spans'
        editor.go_to(24);editor.setFocus();editor.verticalScrollBar().setValue(0);wait(650)
        assert w.grab().save(str(target/'workspace.png'))
        p=Palette(w,w.motion,'Палитра команд',w.commands);p.show();wait(250);p.search.setText('');wait(100)
        assert p.grab().save(str(target/'palette.png'));p.close();p.deleteLater();wait(150)
        times=[];frames=[]
        from PIL import Image
        for n in range(52):
            if n==4:w.console_submit('import time; time.sleep(1.6); print("Готово")')
            if n==9:QTest.mouseMove(w.run_button,QPoint(20,15))
            if n==20:w.tabs.setCurrentWidget(readme)
            if n==31:w.tabs.setCurrentWidget(editor);editor.setFocus()
            if n==42:QTest.mouseMove(w.centralWidget(),QPoint(20,20))
            wait(40);times.append(time.perf_counter())
            image=w.grab().toImage()
            # QImage format depends on platform; use PNG serialization instead.
            from PySide6.QtCore import QBuffer,QByteArray,QIODevice
            raw=QByteArray();stream=QBuffer(raw);stream.open(QIODevice.OpenModeFlag.WriteOnly);image.save(stream,'PNG');stream.close()
            import io
            with Image.open(io.BytesIO(bytes(raw))) as im:
                im=im.convert('RGB');im.thumbnail((1200,780));frames.append(im.copy())
        intervals=[(b-a)*1000 for a,b in zip(times,times[1:])]
        durations=[max(20,round(x/10)*10) for x in intervals]+[max(20,round(statistics.median(intervals)/10)*10)]
        frames[0].save(target/'motion.gif',save_all=True,append_images=frames[1:],duration=durations,loop=0,optimize=False)
        w.shutdown();w.hide();w.deleteLater();wait(150)
        report={'status':'PASS' if not errors else 'FAIL','backend':os.environ.get('QT_QPA_PLATFORM','native'),'python':sys.version,'real_python_output':True,'frames':len(frames),'median_capture_interval_ms':statistics.median(intervals),'presented_fps':'NOT_MEASURED','errors':errors,'computer_use':False}
        (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');sys.excepthook=old
        if errors:raise RuntimeError(errors)
    print(target)

if __name__=='__main__':main()
