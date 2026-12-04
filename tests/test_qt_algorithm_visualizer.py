"""Recorded-state Algorithm Visualizer integration."""
from pathlib import Path
import sys
import tempfile
import unittest
from PySide6.QtCore import QEventLoop,QTimer,QCoreApplication,QEvent,Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from expertidle.documents import Document
from expertidle.storage import Settings
from expertidle.qtui.window import Window
from expertidle.qtui.theme_runtime import T


class AlgorithmVisualizerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.window=Window(Settings(self.root/'profile'),restore=False,start_kernel=False);self.window.interpreter=sys.executable;self.window.show();self.wait(.02)
    def tearDown(self):
        self.window.shutdown();self.window.deleteLater();self.wait(.03);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.temp.cleanup()
    def wait(self,seconds):
        loop=QEventLoop();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec()
    def until(self,predicate,seconds=20):
        if predicate():return
        loop=QEventLoop();timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:loop.quit() if predicate() else None);timer.start();QTimer.singleShot(round(seconds*1000),loop.quit);loop.exec();timer.stop();self.assertTrue(predicate())
    def record(self,source):
        path=self.root/'sort.py';path.write_text(source,encoding='utf-8');editor=self.window.add_document(Document.load(path))
        self.window.record_execution();controller=self.window._trace_history;controller.dialog.run();self.until(lambda:not controller.running and controller.view is not None)
        return editor,controller

    def test_visualizer_is_lazy_and_opening_it_does_not_execute(self):
        self.assertIsNone(self.window._algorithm_visualizer);self.assertIsNone(self.window._trace_history)
        self.window.show_algorithm_visualizer();self.assertIsNotNone(self.window._algorithm_visualizer)
        self.assertFalse(self.window._trace_history.service.stats()['thread']);self.assertEqual(self.window._algorithm_visualizer.tree.topLevelItemCount(),0)

    def test_trace_status_renders_function_markup_as_plain_text(self):
        self.window.show_algorithm_visualizer();panel=self.window._algorithm_visualizer
        event={'path':'safe.py','line':7,'function':'','event':'line','locals':{'values':{}}}
        for function in ('<img src="https://example.invalid/spoof"><b>spoof</b>','<module>'):
            event['function']=function;panel.set_snapshot('run',0,event,[])
            self.assertEqual(panel.status.textFormat(),Qt.TextFormat.PlainText)
            self.assertEqual(panel.status.text(),f'Шаг 1 · safe.py:7 · {function} · line')

    def test_bubble_sort_collection_stack_and_real_two_point_comparison(self):
        source='numbers=[3,1,2]\nfor right in range(2,0,-1):\n for i in range(right):\n  if numbers[i]>numbers[i+1]:\n   numbers[i],numbers[i+1]=numbers[i+1],numbers[i]\n'
        editor,controller=self.record(source);self.window.show_algorithm_visualizer();panel=self.window._algorithm_visualizer
        first=None
        for index in range(controller.model.count):
            controller.panel.select(index);self.until(lambda i=index:controller.view is not None and controller.view['index']==i)
            node=controller.view['event']['locals']['values'].get('numbers')
            if node is not None and node.get('kind')=='list':first=index;break
        self.assertIsNotNone(first);panel.pin_current();controller.panel.select(controller.model.count-1);self.until(lambda:panel.current is not None and panel.current['index']==controller.model.count-1)
        panel.mode.setCurrentIndex(2);panel.render();changes=[panel.tree.topLevelItem(i).text(2) for i in range(panel.tree.topLevelItemCount())]
        self.assertIn('изменено',changes);self.assertLessEqual(self._items(panel.tree),512)
        panel.mode.setCurrentIndex(1);panel.render();self.assertGreater(panel.tree.topLevelItemCount(),0)
        self.assertEqual(panel.current['event']['locals']['values']['numbers']['items'][0]['value'],'1')

    def test_real_container_edges_cycle_and_million_item_snapshot_stay_bounded(self):
        source='mapping={"b":2,"a":1}\nunordered={3,1,2}\nfixed=(4,5)\nempty=[]\ncycle=[]\ncycle.append(cycle)\nhuge=list(range(1000000))\n'
        editor,controller=self.record(source);self.window.show_algorithm_visualizer();panel=self.window._algorithm_visualizer
        controller.panel.select(controller.model.count-1);self.until(lambda:panel.current is not None and panel.current['index']==controller.model.count-1)
        values=panel.current['event']['locals']['values'];self.assertEqual(values['huge']['size'],1000000);self.assertTrue(values['huge']['truncated'])
        for name in ('mapping','unordered','fixed'):
            combo=panel.variables[('mapping','unordered','fixed').index(name)];combo.setCurrentIndex(combo.findData(name))
        panel.render();texts=[panel.tree.topLevelItem(i).text(1) for i in range(panel.tree.topLevelItemCount())]
        self.assertTrue(any('порядок не определён' in text for text in texts));self.assertLessEqual(self._items(panel.tree),512)
        for combo in panel.variables:combo.setCurrentIndex(0)
        panel.variables[0].setCurrentIndex(panel.variables[0].findData('cycle'));panel.render()
        cycle=panel.tree.topLevelItem(0);self.assertEqual(cycle.child(0).text(1),'↩ #'+str(values['cycle']['ref']))
        panel.variables[0].setCurrentIndex(panel.variables[0].findData('empty'));panel.render();self.assertIn('0 элементов',panel.tree.topLevelItem(0).text(1))
        panel.variables[0].setCurrentIndex(panel.variables[0].findData('huge'));panel.render()
        self.assertIn('1000000 элементов',panel.tree.topLevelItem(0).text(1));self.assertLessEqual(self._items(panel.tree),512)

    def test_reduced_motion_keeps_timeline_controls_without_animation(self):
        self.window.apply_preferences({'reduced_motion':True});editor,controller=self.record('items=[3,2,1]\nitems.sort()\n');self.window.show_algorithm_visualizer();panel=self.window._algorithm_visualizer
        controller.panel.select(0);self.until(lambda:panel.current is not None and panel.current['index']==0);before=panel.current['index'];panel.move(1);self.until(lambda:panel.current['index']!=before)
        self.assertTrue(self.window.motion.reduced);self.assertFalse(panel.tree.isAnimated());self.assertFalse(any(timer.isActive() for timer in panel.findChildren(QTimer)))

    def test_light_theme_switch_preserves_trace_index_and_readable_tree_palette(self):
        editor,controller=self.record('items=[2,1]\nitems.sort()\n');self.window.show_algorithm_visualizer();panel=self.window._algorithm_visualizer
        controller.panel.select(controller.model.count-1);self.until(lambda:panel.current is not None and panel.current['index']==controller.model.count-1);index=panel.current['index']
        self.window.apply_preferences({'theme':'Classic Light'});panel.render();self.assertEqual(panel.current['index'],index);self.assertGreater(panel.tree.topLevelItemCount(),0)
        def luminance(value):
            parts=[]
            for channel in (value.redF(),value.greenF(),value.blueF()):parts.append(channel/12.92 if channel<=.04045 else ((channel+.055)/1.055)**2.4)
            return .2126*parts[0]+.7152*parts[1]+.0722*parts[2]
        foreground=luminance(QColor(T('base.white')));background=luminance(QColor(T('base.panel')));contrast=(max(foreground,background)+.05)/(min(foreground,background)+.05)
        self.assertGreaterEqual(contrast,4.5);self.assertIn(T('base.white'),panel.tree.styleSheet());self.assertIn(T('base.panel'),panel.tree.styleSheet())

    def _items(self,tree):
        total=0;pending=[tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
        while pending:
            item=pending.pop();total+=1;pending.extend(item.child(i) for i in range(item.childCount()))
        return total


if __name__=='__main__':unittest.main()
