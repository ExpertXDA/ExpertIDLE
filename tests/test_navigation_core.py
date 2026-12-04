"""Static resolution uses real Jedi, never fabricated definition responses."""
from __future__ import annotations
import tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch
from expertidle.navigation import resolve_definition, identifier_ranges, symbols, source_hash
from expertidle.analysis_worker import analyze
from expertidle.analysis_service import AnalysisService
import time

class NavigationCore(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def resolve(self,source,line,column,**kw):
        return resolve_definition(dict(source=source,line=line,column=column,**kw))['items']
    def test_unsaved_function(self):
        r=self.resolve('def hello():\n    return 1\nhello()\n',3,2)
        self.assertEqual((r[0]['name'],r[0]['line'],r[0]['column'],r[0]['local']),('hello',1,4,True))
    def test_alias_resolves_implementation_not_assignment(self):
        r=self.resolve('def hello():\n    return 1\nalias=hello\nalias()\n',4,2)
        self.assertEqual(r[0]['line'],1)
    def test_method_instance(self):
        r=self.resolve('class A:\n    def work(self):\n        return 1\nA().work()\n',4,7)
        self.assertEqual((r[0]['line'],r[0]['column']),(2,8))
    def test_inherited_method(self):
        r=self.resolve('class A:\n    def work(self): pass\nclass B(A): pass\nB().work()\n',4,6)
        self.assertEqual(r[0]['line'],2)
    def test_import_alias_real_file(self):
        (self.root/'lib.py').write_text('def f(x):\n    return x*2\n')
        s='from lib import f as func\nfunc(4)\n'
        r=self.resolve(s,2,2,path=str(self.root/'main.py'),project=str(self.root))
        self.assertEqual(r[0]['path'],str(self.root/'lib.py'));self.assertEqual(r[0]['line'],1)
    def test_open_dirty_import_not_written(self):
        p=self.root/'lib.py';p.write_text('def f():\n    return 1\n');before=p.read_bytes()
        s='from lib import f\nf()\n';dirty='\n\n\ndef f():\n    return 9\n'
        r=self.resolve(s,2,0,path=str(self.root/'main.py'),project=str(self.root),buffers=[{'path':str(p),'source':dirty}])
        self.assertEqual(r[0]['line'],4);self.assertEqual(r[0]['source_hash'],source_hash(dirty));self.assertEqual(before,p.read_bytes())
    def test_relative_package_import(self):
        (self.root/'pkg').mkdir();(self.root/'pkg/__init__.py').write_text('');(self.root/'pkg/lib.py').write_text('def f(): pass\n')
        s='from .lib import f\nf()\n'
        r=self.resolve(s,2,0,path=str(self.root/'pkg/main.py'),project=str(self.root))
        self.assertTrue(r);self.assertEqual(r[0]['path'],str(self.root/'pkg/lib.py'))
    def test_changed_package_sibling(self):
        (self.root/'pkg').mkdir();(self.root/'pkg/__init__.py').write_text('');(self.root/'pkg/lib.py').write_text('def f(): pass\n')
        s='from pkg.lib import f\nf()\n'
        r=self.resolve(s,2,0,path=str(self.root/'main.py'),project=str(self.root),buffers=[dict(path=str(self.root/'pkg/lib.py'),source='\n\ndef f(): pass\n')])
        self.assertTrue(r);self.assertEqual(r[0]['line'],3)
    def test_ambiguous_callable_returns_choices(self):
        s='def first(): pass\ndef second(): pass\nif unknown:\n    selected=first\nelse:\n    selected=second\nselected()\n'
        r=self.resolve(s,7,2);self.assertEqual({x['name'] for x in r},{'first','second'})
    def test_builtin_stub_is_labeled(self):
        r=self.resolve('print(1)',1,2);self.assertTrue(r);self.assertTrue(r[0]['stub']);self.assertTrue(r[0]['path'].endswith('.pyi'))
    def test_unknown_no_crash(self):self.assertEqual(self.resolve('missing_name()',1,4),[])
    def test_import_never_executes_project(self):
        p=self.root/'sentinel';(self.root/'lib.py').write_text(f'open({str(p)!r},"w").write("bad")\ndef f(): pass\n')
        r=self.resolve('from lib import f\nf()',2,0,path=str(self.root/'main.py'),project=str(self.root))
        self.assertTrue(r);self.assertFalse(p.exists())
    def test_navigation_never_probes_selected_interpreter(self):
        executable=self.root/'python';executable.write_text('replaced')
        with patch('jedi.create_environment',side_effect=AssertionError('selected interpreter was probed')) as create:
            r=self.resolve('def hello(): pass\nhello()',2,2,interpreter=str(executable))
        create.assert_not_called();self.assertEqual((r[0]['name'],r[0]['line']),('hello',1))
    def test_unicode_name(self):
        r=self.resolve('def расчёт():\n    return 42\nрасчёт()\n',3,3);self.assertEqual(r[0]['name'],'расчёт')
    def test_lexical_comments_strings_keywords_not_links(self):
        s='def func():\n    "func()"\n    # func\n    return func\n'
        r=identifier_ranges(s);self.assertEqual(r,{1:[(4,8,'func')],4:[(11,15,'func')]})
    def test_non_bmp_before_identifier(self):
        r=identifier_ranges('label="🐟"; hello()');self.assertIn((11,16,'hello'),r[1])
    def test_incomplete_source_keeps_prior_tokens(self):
        r=identifier_ranges('func(\n');self.assertEqual(r[1][0][2],'func')
    def test_symbols_names_scopes_async(self):
        s='class A:\n    async def load(self):\n        def inner(): pass\n        return inner\n'
        r=symbols(s)['items'];self.assertEqual([x['qualified'] for x in r],['A','A.load','A.load.inner'])
        self.assertEqual([x['column'] for x in r],[6,14,12])
    def test_symbols_invalid_reports_no_guess(self):self.assertIn('синтаксическая',symbols('def :')['message'])
    def test_source_limits(self):
        r=analyze({'source':'x'*400001,'action':'goto'});self.assertTrue(r['limited'])
    def test_overlay_limit(self):
        with self.assertRaises(ValueError):self.resolve('f()',1,0,project=str(self.root),buffers=[{}]*31)
    def test_buffers_outside_project_not_mirrored(self):
        r=self.resolve('def f():pass\nf()',2,0,path=str(self.root/'main.py'),project=str(self.root),buffers=[dict(path='/outside.py',source='f=42')])
        self.assertTrue(r)
    def test_analysis_service_real_navigation_process(self):
        service=AnalysisService()
        try:
            serial=service.request('goto','def hello(): pass\nhello()',line=2,column=2,editor='id',revision=7,cursor=20)
            deadline=time.monotonic()+12;result=[]
            while not result and time.monotonic()<deadline:result=service.drain();time.sleep(.02)
            self.assertTrue(result);self.assertEqual(result[0]['id'],serial);self.assertEqual(result[0]['items'][0]['name'],'hello')
        finally:service.close();service.thread.join(3)

if __name__=='__main__':unittest.main()
