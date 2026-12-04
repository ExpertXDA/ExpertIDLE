"""Real debugpy DAP end-to-end checks, independent of the unverified Qt UI."""
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from expertidle.debugger import DAPClient


class DebugProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE DAP тест ');self.root=Path(self.temp.name)
        self.client=DAPClient();self.backlog=[];self.output=''
    def tearDown(self):self.client.close();self.temp.cleanup()
    def poll(self):
        self.backlog.extend(self.client.drain())
        if self.client.terminal:
            for event in self.client.terminal.drain():self.output+=event.get('text','')
    def wait(self,predicate,timeout=15):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.poll()
            for index,event in enumerate(self.backlog):
                if predicate(event):return self.backlog.pop(index)
            time.sleep(.02)
        self.fail(f'Timeout; backlog={self.backlog[-15:]}; output={self.output[-1000:]}')
    def response(self,seq):
        value=self.wait(lambda e:e.get('type')=='response' and e.get('request_seq')==seq)
        self.assertTrue(value.get('success'),value);return value.get('body',{})
    def request(self,command,args=None):return self.response(self.client.request(command,args))
    def launch(self,source,breakpoints=None,exceptions=None):
        path=self.root/'script.py';path.write_text(source,encoding='utf-8');self.path=path
        self.response(self.client.start());launch=self.client.launch(path,sys.executable,self.root)
        self.wait(lambda e:e.get('event')=='initialized')
        if breakpoints:
            reply=self.request('setBreakpoints',{'source':{'path':str(path)},'breakpoints':breakpoints})
            self.assertTrue(all(b['verified'] for b in reply['breakpoints']),reply)
        self.request('setExceptionBreakpoints',{'filters':exceptions or []});self.request('configurationDone');self.response(launch)
    def stopped(self):
        body=self.wait(lambda e:e.get('event')=='stopped')['body'];self.thread=body['threadId'];return body
    def frame(self):return self.request('stackTrace',{'threadId':self.thread})['stackFrames'][0]
    def evaluate(self,expr,frame):return self.request('evaluate',{'expression':expr,'frameId':frame,'context':'repl'})['result']
    def test_breakpoint_locals_set_variable_step_in_over_out(self):
        self.launch('def twice(value):\n    result=value*2\n    return result\nx=3\ny=twice(x)\nprint("RESULT", y)\n',[{'line':5}])
        self.stopped();frame=self.frame();self.assertEqual(frame['line'],5);self.assertEqual(self.evaluate('x',frame['id']),'3')
        scopes=self.request('scopes',{'frameId':frame['id']})['scopes'];reference=scopes[0]['variablesReference']
        variables=self.request('variables',{'variablesReference':reference})['variables'];self.assertIn('x',[x['name'] for x in variables])
        self.request('setVariable',{'variablesReference':reference,'name':'x','value':'4'});self.assertEqual(self.evaluate('x',frame['id']),'4')
        self.request('stepIn',{'threadId':self.thread});self.stopped();self.assertEqual(self.frame()['name'],'twice')
        self.request('next',{'threadId':self.thread});self.stopped();frame=self.frame();self.assertEqual(self.evaluate('result',frame['id']),'8')
        self.request('stepOut',{'threadId':self.thread});self.stopped();frame=self.frame();self.assertEqual(frame['name'],'<module>')
        if frame['line']==5:
            self.request('next',{'threadId':self.thread});self.stopped();frame=self.frame()
        self.assertEqual(frame['line'],6);self.assertEqual(self.evaluate('y',frame['id']),'8')
        self.request('continue',{'threadId':self.thread});self.wait(lambda e:e.get('event')=='terminated');self.poll();self.assertIn('RESULT 8',self.output)
    def test_conditional_breakpoint(self):
        self.launch('total=0\nfor i in range(5):\n    total+=i\nprint(total)\n',[{'line':3,'condition':'i == 3'}])
        self.stopped();frame=self.frame();self.assertEqual(self.evaluate('i',frame['id']),'3');self.assertEqual(self.evaluate('total',frame['id']),'3')
        self.request('continue',{'threadId':self.thread});self.wait(lambda e:e.get('event')=='terminated')
    def test_uncaught_exception_pause(self):
        self.launch('raise RuntimeError("expected boom")\n',exceptions=['uncaught'])
        body=self.stopped();self.assertEqual(body['reason'],'exception')
        info=self.request('exceptionInfo',{'threadId':self.thread});self.assertIn('RuntimeError',info['exceptionId'])
    def test_integrated_terminal_input(self):
        self.launch('name=input("Name: ")\nprint("Hello", name)\n')
        deadline=time.monotonic()+8
        while 'Name:' not in self.output and time.monotonic()<deadline:self.poll();time.sleep(.02)
        self.assertIn('Name:',self.output);self.assertIsNotNone(self.client.terminal)
        self.client.terminal.write('Кирилл\r' if self.client.terminal.backend!='pipes' else 'Кирилл\n')
        self.wait(lambda e:e.get('event')=='terminated');self.poll();self.assertIn('Hello Кирилл',self.output)

if __name__=='__main__':unittest.main()
