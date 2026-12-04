"""Heavy opt-in panels are singletons and stay process/thread idle when merely shown."""
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QCoreApplication,QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QWidget

from expertidle.qtui.window import Window
from expertidle.storage import Settings


class FeaturePanelLazinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE lazy panels ');self.root=Path(self.temp.name)
        settings=Settings(self.root/'profile');settings.data.update(first_run_complete=True,reduced_motion=True,project=str(self.root))
        self.window=Window(settings,restore=False,start_kernel=False);self.window.resize(1460,920);self.window.show();QTest.qWait(40)
    def tearDown(self):
        self.window.shutdown();self.window.hide();self.window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(30);self.temp.cleanup()

    def test_one_hundred_show_hide_cycles_reuse_widgets_without_workers_or_timers(self):
        self.window.show_execution_history();trace=self.window._trace_history;trace.dock.hide()
        self.window.show_algorithm_visualizer();visualizer=self.window._algorithm_visualizer;self.window.docks['visualizer'].hide()
        self.window.show_test_explorer();tests=self.window._test_explorer;tests.dock.hide()
        self.window.show_environment_manager();environments=self.window._environment_manager;environments.dialog.hide();QTest.qWait(30)
        identities=(id(trace),id(visualizer),id(tests),id(environments));widgets=len(self.window.findChildren(QWidget))
        for cycle in range(100):
            self.window.show_execution_history();trace.dock.hide()
            self.window.show_algorithm_visualizer();self.window.docks['visualizer'].hide()
            self.window.show_test_explorer();tests.dock.hide()
            self.window.show_environment_manager();environments.dialog.hide()
            if cycle%10==9:QTest.qWait(1)
        QTest.qWait(50)
        self.assertEqual((id(self.window._trace_history),id(self.window._algorithm_visualizer),id(self.window._test_explorer),id(self.window._environment_manager)),identities)
        self.assertEqual(len(self.window.findChildren(QWidget)),widgets)
        self.assertFalse(trace.service.stats()['thread']);self.assertFalse(trace.panel.timer.isActive())
        self.assertEqual(tests.service.stats()['threads'],0);self.assertFalse(tests.service.stats()['active'])
        self.assertEqual(environments.service.stats()['threads'],0);self.assertFalse(environments.service.stats()['busy'])
        self.assertIsNone(self.window.kernel.process);self.assertFalse(self.window.motion.active)


if __name__=='__main__':unittest.main()
