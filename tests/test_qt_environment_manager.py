"""Environment Manager remains idle until command and uses real project venv."""
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch
from PySide6.QtCore import QEventLoop,QTimer,QCoreApplication,QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox

from expertidle.storage import Settings
from expertidle.qtui.window import Window


class EnvironmentManagerGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE env Qt тест ');self.root=Path(self.temp.name);self.project=self.root/'проект';self.project.mkdir()
        self.window=Window(Settings(self.root/'profile'),restore=False,start_kernel=False);self.window.interpreter=sys.executable;self.window.set_project(self.project);self.window.show();self.wait(.02)
    def tearDown(self):
        self.window.shutdown();self.window.deleteLater();self.wait(.03);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.temp.cleanup()
    def wait(self,seconds):
        loop=QEventLoop();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec()
    def until(self,predicate,seconds=30):
        if predicate():return
        loop=QEventLoop();timer=QTimer();timer.setInterval(20);timer.timeout.connect(lambda:loop.quit() if predicate() else None);timer.start();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec();timer.stop();self.assertTrue(predicate(),str(self.window._environment_manager.service.stats()))
    def wheel(self):
        path=self.project/'ui_probe-1.0-py3-none-any.whl';dist='ui_probe-1.0.dist-info'
        files={'ui_probe/__init__.py':b'VALUE=42\n','ui_probe/payload.bin':os.urandom(4*1024*1024),dist+'/METADATA':b'Metadata-Version: 2.1\nName: ui-probe\nVersion: 1.0\n',dist+'/WHEEL':b'Wheel-Version: 1.0\nGenerator: ExpertIDLE-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n'}
        files[dist+'/RECORD']=(''.join(name+',,\n' for name in files)+dist+'/RECORD,,\n').encode()
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
            for name,data in files.items():archive.writestr(name,data)
        return path

    def test_dialog_is_lazy_and_open_does_not_probe_or_create(self):
        self.assertIsNone(self.window._environment_manager);self.window.show_environment_manager();manager=self.window._environment_manager
        self.assertFalse(manager.service.stats()['busy']);self.assertEqual(manager.interpreters.topLevelItemCount(),0);self.assertFalse((self.project/'.venv').exists())

    def test_real_discovery_create_activate_and_package_list(self):
        self.window.show_environment_manager();manager=self.window._environment_manager;manager.discover()
        self.until(lambda:not manager.service.stats()['busy']);self.assertGreater(manager.interpreters.topLevelItemCount(),0)
        manager.target.setText('.venv');manager.create();self.until(lambda:(self.project/'.venv').exists() and not manager.service.stats()['busy'],60)
        self.assertTrue(Path(self.window.interpreter).is_relative_to(self.project/'.venv'));self.assertGreater(manager.environments.topLevelItemCount(),0)
        manager.list_packages();self.until(lambda:not manager.service.stats()['busy']);self.assertGreater(manager.packages.topLevelItemCount(),0)
        (self.project/'requirements.txt').write_text('example==1\n',encoding='utf-8');manager.read_requirements();self.until(lambda:not manager.service.stats()['busy']);self.assertIn('example==1',manager.log.toPlainText())

    def test_project_switch_cancels_old_creation_and_never_activates_old_python(self):
        self.window.show_environment_manager();manager=self.window._environment_manager;original=self.window.interpreter;manager.create();self.until(lambda:manager.service.stats()['busy'])
        other=self.root/'новый проект';other.mkdir();self.window.set_project(other);self.until(lambda:not manager.service.stats()['busy'])
        self.assertEqual(self.window.interpreter,original);self.assertIsNone(manager.run_id);self.assertIsNone(manager.operation);self.assertFalse((other/'.venv').exists())

    def test_real_local_wheel_install_keeps_editor_input_and_qt_heartbeat_alive(self):
        self.window.show_environment_manager();manager=self.window._environment_manager;manager.create();self.until(lambda:not manager.service.stats()['busy'],60)
        wheel=self.wheel();editor=self.window.editor();editor.setPlainText('start');editor.moveCursor(QTextCursor.MoveOperation.End)
        ticks=[];timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.append(time.perf_counter()));timer.start()
        self.assertTrue(manager.start('pip',payload={'action':'install','argument':str(wheel)},timeout=180));self.assertTrue(manager.service.stats()['busy'])
        QTest.keyClicks(editor,' responsive');self.until(lambda:not manager.service.stats()['busy'],60);timer.stop()
        self.assertEqual(editor.toPlainText(),'start responsive');self.assertIn('Готово: pip',manager.status.text());self.assertGreater(len(ticks),1)
        if len(ticks)>1:self.assertLess(max(b-a for a,b in zip(ticks,ticks[1:])),1.)
        manager.list_packages();self.until(lambda:not manager.service.stats()['busy']);names={manager.packages.topLevelItem(i).text(0).lower() for i in range(manager.packages.topLevelItemCount())}
        self.assertIn('ui-probe',names)

    def test_busy_input_confirmation_preserves_draft_and_switches_only_after_yes(self):
        self.window.show_environment_manager();manager=self.window._environment_manager
        manager.fill_interpreters([{'path':sys.executable,'version':'test','architecture':'x64'}]);manager.interpreters.setCurrentItem(manager.interpreters.topLevelItem(0))
        self.window.kernel.state='input';self.window.console.input.setPlainText('секретный черновик')
        original=self.window.interpreter
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Cancel):manager.activate(manager.interpreters)
        self.assertEqual(self.window.kernel.state,'input');self.assertEqual(self.window.interpreter,original);self.assertEqual(self.window.console.input.toPlainText(),'секретный черновик')
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Yes):manager.activate(manager.interpreters)
        self.assertEqual(self.window.kernel.state,'offline');self.assertEqual(Path(self.window.interpreter),Path(sys.executable).resolve());self.assertEqual(self.window.console.input.toPlainText(),'секретный черновик')

    def test_requirements_installs_local_wheel_in_selected_venv(self):
        self.window.show_environment_manager();manager=self.window._environment_manager;manager.create();self.until(lambda:not manager.service.stats()['busy'],60)
        wheel=self.wheel();(self.project/'requirements.txt').write_text(str(wheel)+'\n',encoding='utf-8')
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Ok),patch.dict(os.environ,{'PIP_NO_INDEX':'1','PIP_DISABLE_PIP_VERSION_CHECK':'1'},clear=False):
            manager.install_requirements();self.until(lambda:not manager.service.stats()['busy'],60)
        self.assertIn('Готово: pip',manager.status.text());manager.list_packages();self.until(lambda:not manager.service.stats()['busy'])
        names={manager.packages.topLevelItem(i).text(0).lower() for i in range(manager.packages.topLevelItemCount())};self.assertIn('ui-probe',names)

    def test_created_environment_survives_reopen_without_idle_workers(self):
        profile=self.root/'profile';self.window.show_environment_manager();manager=self.window._environment_manager;manager.create();self.until(lambda:not manager.service.stats()['busy'],60)
        selected=Path(self.window.interpreter);self.assertTrue(selected.is_file());self.window.shutdown();self.window.deleteLater();self.wait(.03);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.window=Window(Settings(profile),restore=False,start_kernel=False);self.window.show();self.wait(.02)
        self.assertEqual(Path(self.window.interpreter),selected);self.assertIsNone(self.window._environment_manager);self.assertEqual(self.window.kernel.state,'offline');self.assertFalse(self.window.kernel.threads)

    def test_missing_persisted_interpreter_falls_back_with_visible_warning(self):
        profile=self.root/'missing-profile';settings=Settings(profile);missing=self.root/'удалённый python.exe';settings.data['interpreter']=str(missing);settings.save()
        other=Window(Settings(profile),restore=False,start_kernel=False)
        try:
            self.assertEqual(other._missing_interpreter,str(missing));self.assertTrue(Path(other.interpreter).is_file());self.assertIn('недоступен',other.state_label.text().lower());self.assertIn('⚠',other.python_button.text())
            other.show_environment_manager();self.assertIn('недоступен',other._environment_manager.status.text().lower());self.assertFalse(other._environment_manager.service.stats()['busy'])
        finally:other.shutdown();other.deleteLater();self.wait(.03);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


if __name__=='__main__':unittest.main()
