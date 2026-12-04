"""New heavy feature modules stay out of the startup import graph."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT=Path(__file__).resolve().parents[1]


class FeatureLazinessTests(unittest.TestCase):
    def test_window_import_does_not_load_execution_feature_implementations(self):
        names=['expertidle.trace_insights','expertidle.trace_history','expertidle.test_execution','expertidle.environment_execution',
               'expertidle.qtui.trace_history','expertidle.qtui.algorithm_visualizer','expertidle.qtui.test_explorer','expertidle.qtui.environment_manager']
        code='import json,sys;import expertidle.qtui.window;print(json.dumps([x for x in '+repr(names)+' if x in sys.modules]))'
        result=subprocess.run([sys.executable,'-I','-X','utf8','-c','import sys;sys.path.insert(0,'+repr(str(ROOT)) +');'+code],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',timeout=20,check=True)
        self.assertEqual(json.loads(result.stdout),[])


if __name__=='__main__':unittest.main()
