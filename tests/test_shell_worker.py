"""Real interpreter/IPC checks for complete-cell shell behaviour."""
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from expertidle.kernel import Kernel


class ShellWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ExpertIDLE shell ')
        self.root = Path(self.temp.name)
        self.kernel = Kernel(); self.events = []
        self.kernel.start(sys.executable, self.root)
        self.wait(lambda e: e.get('type') == 'hello')
    def tearDown(self):
        self.kernel.stop(); self.temp.cleanup()
    def wait(self, predicate, timeout=7):
        end = time.monotonic()+timeout
        while time.monotonic() < end:
            batch = self.kernel.drain(); self.events.extend(batch)
            hit = next((e for e in batch if predicate(e)), None)
            if hit is not None: return hit
            time.sleep(.01)
        self.fail(f'Worker timeout: {self.events[-15:]}')
    def cell(self, source):
        self.events=[]; self.kernel.send({'op':'cell','source':source})
        return self.wait(lambda e: e.get('type')=='state' and e.get('state')=='ready')
    def output(self, kind='stdout'):
        return ''.join(e.get('text','') for e in self.events if e.get('type')==kind)
    def assist(self, source, action='complete'):
        self.events=[]; self.kernel.send({'op':'assist','source':source,'cursor':len(source),'action':action})
        return self.wait(lambda e:e.get('type')=='assist')
    def test_displayhook_multiple_expressions_and_last_result(self):
        self.assertTrue(self.cell('6*7\n10+1')['ok']); self.assertEqual(self.output(),'42\n11\n')
        self.cell('_'); self.assertEqual(self.output(),'11\n')
    def test_compound_cell_runs_as_single_editable_unit(self):
        self.cell('values=[]\nfor i in range(5):\n    if i % 2 == 0:\n        values.append(i)\nvalues')
        self.assertEqual(self.output(),'[0, 2, 4]\n')
    def test_unicode_function_cell(self):
        self.cell('def привет(имя):\n    return "Привет, " + имя\n\nпривет("Мир 🐾")')
        self.assertIn('Привет, Мир 🐾', self.output())
    def test_future_flags_persist_across_cells(self):
        self.cell('from __future__ import annotations')
        self.assertTrue(self.cell('def f(x: NeverDefined):\n    return x')['ok'])
        self.cell("f.__annotations__['x']"); self.assertIn('NeverDefined',self.output())
    def test_syntax_error_does_not_break_session(self):
        result=self.cell('if :'); self.assertFalse(result['ok']); self.assertIn('SyntaxError',self.output('stderr'))
        self.cell('2+2'); self.assertEqual(self.output(),'4\n')
    def test_traceback_contains_source_and_state(self):
        result=self.cell('value=3\nvalue/0')
        self.assertFalse(result['ok']); self.assertIn('ZeroDivisionError',self.output('stderr')); self.assertIn('value/0',self.output('stderr'))
        self.cell('value'); self.assertEqual(self.output(),'3\n')
    def test_live_namespace_completion(self):
        self.cell('names=[]\nimport math')
        self.assertIn('append',[x['name'] for x in self.assist('names.ap')['items']])
        self.assertIn('sqrt',[x['name'] for x in self.assist('math.sq')['items']])
    def test_completion_reads_instance_fields_without_properties(self):
        self.cell('hits=[]\nclass Item:\n    def __init__(self):\n        self.label="A"\n    @property\n    def danger(self):\n        hits.append(1)\n        return []\nitem=Item()')
        names=[x['name'] for x in self.assist('item.la')['items']]; self.assertIn('label',names)
        self.assertEqual(self.assist('item.danger.ap')['items'],[])
        self.cell('hits'); self.assertEqual(self.output(),'[]\n')
    def test_custom_dir_is_not_executed(self):
        self.cell('hits=[]\nclass Item:\n    def __dir__(self):\n        hits.append(1)\n        return []\nitem=Item()')
        self.assist('item.'); self.cell('hits'); self.assertEqual(self.output(),'[]\n')
    def test_live_calltip(self):
        self.cell('def greet(name, *args, loud=False, **kwargs):\n    """Return a greeting."""\n    return name')
        result=self.assist('greet(', 'tip'); self.assertIn('greet(name',result['tip']); self.assertIn('Return a greeting.',result['tip'])
    def test_input_preserves_whitespace_and_unicode(self):
        self.events=[]; self.kernel.send({'op':'cell','source':'name=input("Имя: ")\nrepr(name)'})
        self.wait(lambda e:e.get('state')=='input'); self.kernel.write_input('  Аксолотль 🐾  ')
        self.wait(lambda e:e.get('state')=='ready'); self.assertIn("'  Аксолотль 🐾  '",self.output())
    def test_help_interactive_then_return_to_shell(self):
        self.events=[]; self.kernel.send({'op':'cell','source':'help()'})
        self.wait(lambda e:e.get('state')=='input'); self.kernel.write_input('quit')
        self.wait(lambda e:e.get('state')=='ready'); self.assertIn('help',self.output().lower())
        self.cell('7*6'); self.assertEqual(self.output(),'42\n')
    @unittest.skipIf(os.name=='nt', 'POSIX SIGINT path; Windows cooperative path requires a native run')
    def test_interrupt_loop_preserves_variables(self):
        self.cell('answer=42')
        self.events=[]; self.kernel.send({'op':'cell','source':'while True:\n    pass'})
        self.wait(lambda e:e.get('state')=='busy'); time.sleep(.03); self.kernel.interrupt()
        result=self.wait(lambda e:e.get('state')=='ready'); self.assertFalse(result['ok']); self.assertIn('KeyboardInterrupt',self.output('stderr'))
        self.cell('answer'); self.assertEqual(self.output(),'42\n')
    @unittest.skipIf(os.name=='nt', 'POSIX SIGINT path; Windows pipe interruption is NOT_RUN here')
    def test_interrupt_input_preserves_session(self):
        self.events=[]; self.kernel.send({'op':'cell','source':'input("waiting:")'})
        self.wait(lambda e:e.get('state')=='input'); self.kernel.interrupt()
        self.wait(lambda e:e.get('state')=='ready'); self.cell('8'); self.assertEqual(self.output(),'8\n')
    def test_cell_exit_ends_only_worker(self):
        self.events=[]; self.kernel.send({'op':'cell','source':'exit()'})
        self.wait(lambda e:e.get('type')=='exit'); self.assertFalse(self.kernel.process and self.kernel.process.poll() is None)
    def test_stdin_eof_reported_to_input(self):
        self.events=[]; self.kernel.send({'op':'cell','source':'input()'})
        self.wait(lambda e:e.get('state')=='input'); self.kernel.send_eof()
        result=self.wait(lambda e:e.get('state')=='ready'); self.assertFalse(result['ok']); self.assertIn('EOFError',self.output('stderr'))

if __name__=='__main__': unittest.main()
