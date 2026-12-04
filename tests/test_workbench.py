from __future__ import annotations
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from expertidle.workbench import search_text, qt_ranges, format_source
from expertidle.workbench_service import WorkbenchService
from expertidle.gitservice import GitOutputLimitError, GitService, MAX_GIT_OUTPUT
from expertidle.history import parse_history, commit


class TextOperations(unittest.TestCase):
    def test_literal_metacharacters(self):
        self.assertEqual(search_text('x.* xyy x.*','.*')['matches'],[[1,3],[9,11]])
    def test_case_insensitive(self):
        self.assertEqual(search_text('Hello HELLO hello','hello')['count'],3)
    def test_case_sensitive(self):
        self.assertEqual(search_text('Hello HELLO hello','hello',case=True)['count'],1)
    def test_whole_unicode_word(self):
        self.assertEqual(search_text('кот коты xкот кот','кот',whole=True)['matches'],[[0,3],[14,17]])
    def test_regex_groups(self):
        r=search_text('a=1 b=22',r'(\w)=(\d+)',regex=True,replacement=r'\1: \2')
        self.assertEqual(r['text'],'a: 1 b: 22');self.assertEqual(r['replaced'],2)
    def test_invalid_regex(self):
        with self.assertRaises(Exception):search_text('a','[',regex=True)
    def test_zero_width_progresses(self):
        r=search_text('a\nb',r'^',regex=True,replacement='> ')
        self.assertEqual(r['text'],'> a\n> b');self.assertEqual(r['count'],2)
    def test_empty_search_noop(self):
        self.assertEqual(search_text('abc','',replacement='x')['matches'],[])
    def test_literal_backslashes(self):
        self.assertEqual(search_text('foo','foo',replacement=r'\g<1>')['text'],r'\g<1>')
    def test_replacement_limit_is_not_partial(self):
        result=search_text('a'*8,'a',replacement='b',limit=4)
        self.assertTrue(result['limited']);self.assertNotIn('text',result)
    def test_replace_one_occurrence(self):
        r=search_text('a a a','a',replacement='B',only_index=1)
        self.assertEqual(r['text'],'a B a');self.assertEqual(r['replaced'],1)
    def test_utf16_non_bmp(self):
        self.assertEqual(qt_ranges('🐟a🐟b',[[1,2],[3,4]]),[(2,3),(5,6)])
    def test_source_limit(self):
        with self.assertRaises(ValueError):search_text('a'*(2*1024*1024+1),'a')
    def test_regex_query_limit(self):
        with self.assertRaises(ValueError):search_text('a','a'*2049)
    def test_no_code_execution(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'sentinel';source=f"open({str(p)!r}, 'w').write('bad')"
            search_text(source,'open',replacement='not_open');self.assertFalse(p.exists())
    def test_format_uses_stdin_not_filename_argument(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'моя программа.py';p.write_text('x=1')
            response=subprocess.CompletedProcess([],0,b'x = 1\n',b'')
            with patch('subprocess.run',return_value=response) as call:
                result=format_source('x=1',sys.executable,str(p),tool='ruff')
            args=call.call_args.args[0];self.assertEqual(args[-1],'-');self.assertIn('--stdin-filename',args)
            self.assertNotIn('shell',call.call_args.kwargs);self.assertEqual(call.call_args.kwargs['input'],b'x=1')
            self.assertEqual(p.read_text(),'x=1');self.assertTrue(result['changed'])
    def test_formatter_missing_explicit_error(self):
        with tempfile.TemporaryDirectory() as d:
            def missing(args,**kw):return subprocess.CompletedProcess(args,1,b'',('No module named '+args[3]).encode())
            with patch('subprocess.run',side_effect=missing):
                with self.assertRaisesRegex(ValueError,'Ruff/Black'):format_source('x=1',sys.executable,str(Path(d)/'a.py'))
    def test_formatter_error_not_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            with patch('subprocess.run',return_value=subprocess.CompletedProcess([],2,b'',b'invalid syntax')) as call:
                with self.assertRaisesRegex(ValueError,'invalid syntax'):format_source('x=',sys.executable,str(Path(d)/'a.py'))
                self.assertEqual(call.call_count,1)
    def test_formatter_unknown_tool(self):
        with self.assertRaises(ValueError):format_source('','python','a.py',tool='shell')


class WorkbenchProcesses(unittest.TestCase):
    def setUp(self):self.service=WorkbenchService()
    def tearDown(self):self.service.close();self.service.thread.join(3)
    def wait(self,id,seconds=6):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            for result in self.service.drain():
                if result['id']==id:return result
            time.sleep(.02)
        self.fail('worker timeout')
    def test_real_regex_worker(self):
        id=self.service.submit('search',source='🐟 x=3',needle=r'\d',options={'regex':True},editor='test',revision=1)
        result=self.wait(id);self.assertEqual(result['matches'],[[4,5]]);self.assertEqual(result['revision'],1)
    def test_catastrophic_regex_is_stopped(self):
        id=self.service.submit('search',source='a'*100000+'!',needle=r'(a+)+$',options={'regex':True})
        result=self.wait(id);self.assertIn('остановлена',result['error']);self.assertIsNone(self.service.process)
    def test_actual_missing_formatter_report(self):
        with tempfile.TemporaryDirectory() as d:
            id=self.service.submit('format',source='x=1',interpreter='/does/not/exist/python',filename=str(Path(d)/'a.py'))
            self.assertIn('не найден',self.wait(id)['error'])
    def test_close_cancels_worker(self):
        self.service.submit('search',source='a'*100000+'!',needle=r'(a+)+$',options={'regex':True})
        deadline=time.monotonic()+3
        while self.service.process is None and time.monotonic()<deadline:time.sleep(.02)
        process=self.service.process;self.assertIsNotNone(process);self.service.close();self.service.thread.join(3)
        self.assertIsNotNone(process.poll());self.assertFalse(self.service.thread.is_alive())


class GitHistory(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.git('init','-q','-b','main');self.git('config','user.name','Тест');self.git('config','user.email','test@example.invalid')
        (self.root/'данные.py').write_text('x=1\n',encoding='utf-8');self.git('add','.');self.git('commit','-qm','Первый коммит')
        (self.root/'данные.py').write_text('x = 2\n',encoding='utf-8');self.git('add','.');self.git('commit','-qm','Исправить значение')
    def tearDown(self):self.temp.cleanup()
    def git(self,*args):return subprocess.check_output(['git',*args],cwd=self.root)
    def task(self,action,**kw):return GitService.execute(dict(action=action,cwd=str(self.root),**kw))
    def test_unicode_history(self):
        r=self.task('history');self.assertEqual(len(r['items']),2);self.assertEqual(r['items'][0]['subject'],'Исправить значение')
        self.assertEqual(r['items'][0]['author'],'Тест');self.assertFalse(r['more'])
    def test_diff_readonly(self):
        before=self.git('status','--porcelain');head=self.git('rev-parse','HEAD');index=(self.root/'.git/index').read_bytes();text=(self.root/'данные.py').read_bytes()
        result=self.task('commit_detail',oid=head.decode().strip())
        self.assertIn('+x = 2',result['text']);self.assertEqual(self.git('status','--porcelain'),before);self.assertEqual(self.git('rev-parse','HEAD'),head)
        self.assertEqual((self.root/'.git/index').read_bytes(),index);self.assertEqual((self.root/'данные.py').read_bytes(),text)
    def test_invalid_revision_rejected(self):
        with self.assertRaises(ValueError):self.task('commit_detail',oid='--exec=bad')
    def test_history_offset(self):self.assertEqual(len(self.task('history',offset=1)['items']),1)
    def test_empty_repository(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(['git','init','-q',d],check=True)
            self.assertEqual(GitService.execute({'action':'history','cwd':d})['items'],[])
    def test_external_diff_not_executed(self):
        sentinel=self.root/'should-not-exist';script=self.root/'hook.sh';script.write_text(f'#!/bin/sh\ntouch "{sentinel}"\n');script.chmod(0o755)
        self.git('config','diff.external',str(script))
        self.task('commit_detail',oid=self.git('rev-parse','HEAD').decode().strip());self.assertFalse(sentinel.exists())
    def test_parser_rejects_incomplete_hash(self):
        with self.assertRaises(ValueError):parse_history(b'bad\0Author\0Date\0Subject\0')

class HistoryBounds(unittest.TestCase):
    def test_hard_cap_never_queries_past_5000(self):
        from expertidle.history import history
        calls=[]
        result=history(lambda *args:calls.append(args),'root',offset=5000)
        self.assertEqual(result['items'],[]);self.assertFalse(result['more']);self.assertEqual(calls,[])


class GitCommandBounds(unittest.TestCase):
    class Stream(io.BytesIO):
        def close(self):pass

    class Process:
        def __init__(self,stdout,stderr,returncode=None):
            self.stdout=stdout;self.stderr=stderr;self.returncode=returncode
        def poll(self):return self.returncode

    def test_stdout_and_stderr_overflow_terminate_with_bounded_reads(self):
        payload=b'x'*(MAX_GIT_OUTPUT+4096)
        for output in ('stdout','stderr'):
            streams={name:self.Stream(payload if name==output else b'') for name in ('stdout','stderr')}
            process=self.Process(streams['stdout'],streams['stderr'])
            def terminate(owned):owned.returncode=-9
            with self.subTest(output=output), \
                 patch('expertidle.gitservice.git_executable',return_value='git'), \
                 patch('expertidle.process_owner.spawn_owned',return_value=process), \
                 patch('expertidle.processes.kill_tree',side_effect=terminate) as kill:
                with self.assertRaisesRegex(GitOutputLimitError,'превышает ограничение'):
                    GitService.command('.', 'status')
            self.assertEqual(streams[output].tell(),MAX_GIT_OUTPUT+1)
            kill.assert_called_once_with(process)

    def test_under_limit_output_is_preserved(self):
        process=self.Process(self.Stream(b'normal output'),self.Stream(b''),returncode=0)
        with patch('expertidle.gitservice.git_executable',return_value='git'), \
             patch('expertidle.process_owner.spawn_owned',return_value=process), \
             patch('expertidle.processes.kill_tree'):
            self.assertEqual(GitService.command('.', 'status'),b'normal output')
