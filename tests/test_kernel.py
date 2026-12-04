from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from expertidle.kernel import Kernel

class KernelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE тест ')
        self.root=Path(self.temp.name)
        self.kernel=Kernel();self.received=[]
        self.kernel.start(sys.executable,self.root)
        self.wait(lambda e:e.get('type')=='hello')
    def tearDown(self):
        self.kernel.stop();self.temp.cleanup()
    def wait(self,predicate,timeout=6):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            events=self.kernel.drain()
            self.received.extend(events)
            for event in events:
                if predicate(event):return event
            time.sleep(.01)
        self.fail(f'Timed out. Events: {self.received[-20:]}')
    def command(self,command):
        self.received=[];self.kernel.send(command)
        return self.wait(lambda e:e.get('type')=='state' and e.get('state')=='ready')
    def output(self,kind='stdout'):
        return ''.join(e.get('text','') for e in self.received if e.get('type')==kind)
    def run_source(self,source,name='script.py'):
        path=self.root/name;path.write_text(source,encoding='utf-8')
        result=self.command({'op':'run','path':str(path)})
        return result,path
    def test_repl_result(self):
        self.command({'op':'console','source':'6 * 7'});self.assertEqual(self.output(),'42\n')
    def test_repl_state_persists(self):
        self.command({'op':'console','source':'answer = 42'})
        self.command({'op':'console','source':'answer + 1'});self.assertEqual(self.output(),'43\n')
    def test_multiline_console(self):
        self.assertTrue(self.command({'op':'console','source':'for i in range(3):'})['more'])
        self.assertTrue(self.command({'op':'console','source':'    print(i)'})['more'])
        self.assertFalse(self.command({'op':'console','source':''})['more'])
        self.assertEqual(self.output(),'0\n1\n2\n')
    def test_unicode_input_and_output(self):
        path=self.root/'ввод.py';path.write_text('name=input("Имя? ")\nprint("Привет, "+name)\n',encoding='utf-8')
        self.received=[];self.kernel.send({'op':'run','path':str(path)})
        self.wait(lambda e:e.get('state')=='input')
        self.assertIn('Имя? ',self.output())
        self.kernel.write_input('Эксперт 🐍');self.wait(lambda e:e.get('state')=='ready')
        self.assertIn('Привет, Эксперт 🐍',self.output())
    def test_stdin_read_until_eof(self):
        path=self.root/'input.py';path.write_text('import sys\nvalue=sys.stdin.read()\nprint(repr(value))\n')
        self.received=[];self.kernel.send({'op':'run','path':str(path)})
        self.wait(lambda e:e.get('state')=='input')
        self.kernel.write_input('first');self.kernel.write_input('second');self.kernel.send_eof()
        self.wait(lambda e:e.get('state')=='ready');self.assertIn("'first\\nsecond\\n'",self.output())
    def test_stdin_buffer(self):
        path=self.root/'binary.py';path.write_text('import sys\nprint(sys.stdin.buffer.readline())\n')
        self.received=[];self.kernel.send({'op':'run','path':str(path)});self.wait(lambda e:e.get('state')=='input')
        self.kernel.write_input('abc');self.wait(lambda e:e.get('state')=='ready');self.assertIn("b'abc\\n'",self.output())
    def test_traceback_and_surviving_console(self):
        result,_=self.run_source('x = 10\nraise ValueError("тест")\n')
        self.assertFalse(result['ok']);self.assertIn('ValueError: тест',self.output('stderr'))
        self.command({'op':'console','source':'x'});self.assertEqual(self.output(),'10\n')
    def test_syntax_error(self):
        result,_=self.run_source('if:\n')
        self.assertFalse(result['ok']);self.assertIn('SyntaxError',self.output('stderr'))
    def test_system_exit_does_not_close_editor_worker(self):
        result,_=self.run_source('raise SystemExit(2)\n')
        self.assertFalse(result['ok']);self.assertIn('SystemExit(2)',self.output('stderr'))
        self.command({'op':'console','source':'1+1'});self.assertIn('2',self.output())
    def test_import_cwd_file_and_main(self):
        (self.root/'helper.py').write_text('VALUE=123\n')
        result,path=self.run_source('import helper,os,sys\nprint(helper.VALUE)\nprint(__name__)\nprint(__file__)\nprint(os.getcwd())\nprint(sys.argv[0])\n')
        self.assertTrue(result['ok']);self.assertIn('123\n__main__\n',self.output());self.assertIn(str(path),self.output());self.assertIn(str(self.root),self.output())
    def test_current_project_import_in_repl(self):
        (self.root/'helper.py').write_text('VALUE=456\n')
        self.command({'op':'console','source':'import helper; print(helper.VALUE)'});self.assertIn('456',self.output())
    def test_utf8_binary_output_split(self):
        self.run_source("import sys\ndata='Привет 🐍'.encode('utf-8')\nfor b in data: sys.stdout.buffer.write(bytes([b]))\n")
        self.assertEqual(self.output(),'Привет 🐍')
    def test_native_fd_output(self):
        self.run_source("import os\nos.write(1, b'native output\\n')\n")
        deadline=time.monotonic()+1
        while 'native output' not in self.output() and time.monotonic()<deadline:
            self.received.extend(self.kernel.drain());time.sleep(.01)
        self.assertIn('native output',self.output())
    def test_stop_infinite_loop_and_restart(self):
        path=self.root/'loop.py';path.write_text('while True: pass\n')
        self.kernel.send({'op':'run','path':str(path)});self.wait(lambda e:e.get('state')=='busy')
        old=self.kernel.process;started=time.monotonic();self.kernel.start(sys.executable,self.root)
        self.wait(lambda e:e.get('type')=='hello')
        self.assertIsNotNone(old.poll());self.assertLess(time.monotonic()-started,5)
        self.command({'op':'console','source':'3+4'});self.assertEqual(self.output(),'7\n')
    def test_restart_resets_namespace(self):
        self.command({'op':'console','source':'secret_name=3'})
        self.kernel.start(sys.executable,self.root);self.wait(lambda e:e.get('type')=='hello')
        self.command({'op':'console','source':'secret_name'});self.assertIn('NameError',self.output('stderr'))
    def test_exec_selection(self):
        self.command({'op':'exec','source':'total=20\nprint(total+22)'});self.assertEqual(self.output(),'42\n')
    def test_bad_executable_does_not_leave_process(self):
        with self.assertRaises(OSError):self.kernel.start(str(self.root/'does-not-exist'),self.root)
        self.assertIsNone(self.kernel.process)
    def test_stdout_contains_json_without_confusing_protocol(self):
        self.run_source('print(\'{"type":"exit","code":999}\')\nprint("still running")\n')
        self.assertIn('still running',self.output());self.assertEqual(self.kernel.state,'ready')
