"""Deterministic screenshots for new feature panels; no Computer Use."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QEventLoop,QTimer
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from expertidle.documents import Document
from expertidle.storage import Settings
from expertidle.qtui.window import Window


def wait_until(predicate,seconds=25):
    if predicate():return True
    loop=QEventLoop();timer=QTimer();timer.setInterval(15);timer.timeout.connect(lambda:loop.quit() if predicate() else None);timer.start();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec();timer.stop();return bool(predicate())


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--theme',default='Expert Night');args=parser.parse_args()
    output=Path(args.output);output.mkdir(parents=True,exist_ok=True);app=QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE feature visual ') as temporary:
        root=Path(temporary);project=root/'Проект алгоритмов';project.mkdir();profile=root/'profile';settings=Settings(profile)
        settings.data.update(theme=args.theme,first_run_complete=True,reduced_motion=True,motion_quality='economy',project=str(project))
        source='numbers=[7,2,5,1,4]\nfor right in range(len(numbers)-1,0,-1):\n for index in range(right):\n  if numbers[index]>numbers[index+1]:\n   numbers[index],numbers[index+1]=numbers[index+1],numbers[index]\nprint(numbers)\n'
        path=project/'bubble_sort.py';path.write_text(source,encoding='utf-8')
        window=Window(settings,restore=False,start_kernel=False);window.interpreter=sys.executable;window.resize(1460,940);window.show();editor=window.add_document(Document.load(path))
        window.record_execution();controller=window._trace_history;controller.dialog.run()
        if not wait_until(lambda:not controller.running and controller.view is not None):raise RuntimeError('trace visual fixture timed out')
        window.show_algorithm_visualizer();app.processEvents();visual=output/'visualizer.png';window.grab().save(str(visual))
        tests=window.test_explorer();records=[
            {'test_id':'tests.test_sort.SortTests.test_order','framework':'unittest','source_path':'tests/test_sort.py','line':12,'status':'passed','duration':.018},
            {'test_id':'tests.test_sort.SortTests.test_duplicates','framework':'unittest','source_path':'tests/test_sort.py','line':18,'status':'failed','duration':.027,'message':'AssertionError'},
            {'test_id':'tests.test_io.IOTests.test_unicode','framework':'unittest','source_path':'tests/test_io.py','line':9,'status':'skipped','duration':.001,'message':'Windows only'}]
        tests.records=list(records);tests.model.reset_records(records);tests.status.setText('Готово: 3, проблем: 1');tests.show();tests.tree.expandAll();app.processEvents();test_image=output/'test-explorer.png';window.grab().save(str(test_image))
        manager=window.environment_manager();manager.fill_interpreters([{'path':sys.executable,'version':sys.version.split()[0],'architecture':'64bit'}]);manager.fill_envs([{'path':str(project/'.venv'),'python':str(project/'.venv/Scripts/python.exe'),'incomplete':False,'available':True}]);manager.show();app.processEvents();environment=output/'environment-manager.png';manager.dialog.grab().save(str(environment))
        report={'theme':args.theme,'images':[str(visual),str(test_image),str(environment)],'trace_events':controller.model.count,'insight_badges':len(editor.insight_badges),'errors':[]}
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        window.shutdown();window.close();app.processEvents()
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
