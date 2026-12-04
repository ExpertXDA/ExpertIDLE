"""Test Explorer trust gate, structured results and virtual model."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QEventLoop,QTimer,QCoreApplication,QEvent
from PySide6.QtWidgets import QApplication,QMessageBox

from expertidle.storage import Settings
from expertidle.qtui.window import Window
from expertidle.qtui.test_explorer import TestTreeModel


class TestExplorerGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'проект с тестами';self.project.mkdir()
        self.window=Window(Settings(self.root/'profile'),restore=False,start_kernel=False);self.window.interpreter=sys.executable;self.window.set_project(self.project);self.window.show();self.wait(.02)
    def tearDown(self):
        self.window.shutdown();self.window.deleteLater();self.wait(.03);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.temp.cleanup()
    def wait(self,seconds):
        loop=QEventLoop();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec()
    def until(self,predicate,seconds=20):
        if predicate():return
        loop=QEventLoop();timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:loop.quit() if predicate() else None);timer.start();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec();timer.stop();self.assertTrue(predicate())

    def test_open_and_denied_discovery_never_import_project(self):
        sentinel=self.project/'sentinel';(self.project/'test_side.py').write_text('from pathlib import Path\nPath('+repr(str(sentinel))+').write_text("bad")\n',encoding='utf-8')
        self.window.show_test_explorer();controller=self.window._test_explorer
        self.assertFalse(sentinel.exists());self.assertFalse(controller.service.stats()['active'])
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Cancel):controller.discover()
        self.wait(.05);self.assertFalse(sentinel.exists());self.assertEqual(controller.model.rowCount(),0)

    def test_trusted_unittest_discovery_run_and_rerun_failed(self):
        (self.project/'test_real.py').write_text('import unittest\nclass Cases(unittest.TestCase):\n def test_ok(self): pass\n def test_bad(self): self.assertEqual(1,2)\n',encoding='utf-8')
        self.window.show_test_explorer();controller=self.window._test_explorer
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Yes):controller.discover()
        self.until(lambda:not controller.service.stats()['active'] and len(controller.model.by_id)==2)
        controller.run_all();self.until(lambda:not controller.service.stats()['active'] and len(controller.results)==2)
        self.assertEqual({r['status'] for r in controller.results.values()},{'passed','failed'});self.assertEqual(len(controller.failed),1)
        controller.rerun_failed();self.until(lambda:not controller.service.stats()['active'] and len(controller.results)==1)
        self.assertEqual(set(controller.results),set(controller.failed));self.assertIn('проблем: 1',controller.status.text())

    def test_ten_thousand_records_use_one_model_without_item_widgets(self):
        model=TestTreeModel();records=[{'test_id':f'mod.Case.test_{i}','framework':'unittest','source_path':'tests/test_many.py','line':i+1,'status':'not_run'} for i in range(10000)]
        model.reset_records(records);self.assertEqual(len(model.by_id),10000);self.assertEqual(model.columnCount(),3)

    def test_project_switch_cancels_and_ignores_old_test_run(self):
        (self.project/'test_wait.py').write_text('import time,unittest\nclass T(unittest.TestCase):\n def test_wait(self): time.sleep(60)\n',encoding='utf-8')
        self.window.show_test_explorer();controller=self.window._test_explorer
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Yes):controller.discover()
        self.until(lambda:not controller.service.stats()['active'] and controller.model.by_id)
        controller.run_all();self.until(lambda:controller.service.stats()['active'])
        other=self.root/'другой проект';other.mkdir();self.window.set_project(other)
        self.until(lambda:not controller.service.stats()['active']);self.assertEqual(controller.model.rowCount(),0);self.assertFalse(controller.results);self.assertIsNone(controller.run_id)

    def test_source_change_during_run_marks_old_revision_instead_of_current_source(self):
        source=self.project/'test_revision.py';marker=self.project/'run-started'
        source.write_text('import time,unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n def test_wait(self): Path('+repr(str(marker))+').write_text("yes"); time.sleep(.35); self.assertEqual(1,1)\n',encoding='utf-8')
        self.window.show_test_explorer();controller=self.window._test_explorer
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Yes):controller.discover()
        self.until(lambda:not controller.service.stats()['active'] and controller.model.by_id);controller.run_all();self.until(lambda:marker.exists())
        source.write_text('import unittest\nclass T(unittest.TestCase):\n def test_wait(self): self.fail("new revision")\n',encoding='utf-8')
        self.until(lambda:not controller.service.stats()['active'] and controller.results)
        result=next(iter(controller.results.values()));self.assertEqual(result['status'],'passed');self.assertTrue(result['source_changed']);self.assertEqual(len(result['source_revision']),64)
        self.assertIn('прошлой ревизии',controller.status.text());self.assertIn('Исходник изменён',controller.output.toPlainText())


if __name__=='__main__':unittest.main()
