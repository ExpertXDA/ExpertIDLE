"""Live Insights reads only bounded states already recorded by TraceStore."""
from pathlib import Path
import tempfile
import unittest
import uuid

from expertidle.trace_data import TraceStore
from expertidle.trace_insights import classify,project
from expertidle.trace_recorder import Recorder


class TraceInsightsTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def record(self,source):
        path=self.root/'program.py';recorder=Recorder(self.root)
        try:
            with recorder:exec(compile(source,str(path),'exec'),{'__name__':'__main__'})
        except BaseException:pass
        store=TraceStore(uuid.uuid4().hex,{'program.py':source})
        for raw in recorder.events:store.append(raw)
        store.finish(recorder.summary());return project(store,'program.py')

    def test_assignment_loop_return_and_exception_use_recorded_values(self):
        result=self.record('def f(v):\n x=v*2\n return x\ny=f(3)\nfor i in range(3):\n z=i\nraise ValueError("bad")\n')
        rows={row['line']:row for row in result['badges']}
        self.assertEqual(rows[2]['text'],'x = 6 : int');self.assertEqual(rows[3]['text'],'return = 6 : int')
        self.assertEqual(rows[3]['count'],1);self.assertEqual(rows[6]['count'],3);self.assertIn('z = 2',rows[6]['text'])
        self.assertEqual(rows[7]['kind'],'error');self.assertEqual(rows[7]['text'],'ValueError')

    def test_projection_does_not_call_user_repr_property_or_execute_again(self):
        sentinel=self.root/'called'
        source='class Evil:\n @property\n def value(self):\n  open('+repr(str(sentinel))+',"w").write("property")\n def __repr__(self):\n  open('+repr(str(sentinel))+',"w").write("repr")\nx=Evil()\ny=1\n'
        result=self.record(source);self.assertFalse(sentinel.exists())
        rows={row['line']:row for row in result['badges']};self.assertIn('снимок недоступен',rows[7]['text'])

    def test_classification_and_output_are_bounded(self):
        source='\n'.join('x='+str(i) for i in range(300))+'\n'
        result=self.record(source);self.assertEqual(len(result['badges']),250);self.assertEqual(result['omitted'],50)
        self.assertLessEqual(result['bytes'],1024*1024);self.assertEqual(len(classify('if ready:\n x=1\n')[1][1]),1)


if __name__=='__main__':unittest.main()
