"""Static edit semantics, lexical binding safety, previews and worker contracts."""
from pathlib import Path
import ast
import tempfile
import time
import unittest
import uuid

from expertidle.code_actions import actions,dispatch
from expertidle.code_edits import apply_edits,diagnostics_context,source_hash
from expertidle.analysis_worker import diagnose,analyze
from expertidle.python_scopes import Scopes

CONTEXT={'document_id':'f166a4ed3cb84525982a687c16bca324','revision':7}


def action(source,kind,*,line=1,column=0):
    result=actions({'source':source,'line':line,'column':column},CONTEXT)
    return next(a for a in result['actions'] if a['kind']==kind)


class CodeActionTests(unittest.TestCase):
    def test_unused_simple_import_and_inline_comment_preservation(self):
        for source,expected in [('import os\nprint(1)\n','print(1)\n'),('import os  # keep comment\n','# keep comment\n'),
                                ('import os; print(1)\n','print(1)\n'),('print(1); import os\n','print(1)\n')]:
            with self.subTest(source=source):self.assertEqual(apply_edits(source,action(source,'unused-import')['edits']),expected)
    def test_multi_import_first_middle_last_preserve_used_names(self):
        cases=[('from math import sin, sqrt, cos\nprint(sqrt(4), cos(0))\n','sin'),
               ('from math import sqrt, sin, cos\nprint(sqrt(4), cos(0))\n','sin'),
               ('from math import sqrt, sin\nprint(sqrt(4))\n','sin')]
        for source,name in cases:
            result=action(source,'unused-import');after=apply_edits(source,result['edits']);compile(after,'<test>','exec')
            self.assertIn('sqrt',after);self.assertNotIn(name,after);self.assertIn('--- До правки',result['diff'])
    def test_multiline_import_and_comments_are_not_destroyed(self):
        source='from math import (\n    sqrt,\n    sin,\n)\nprint(sqrt(4))\n'
        result=action(source,'unused-import',line=3);after=apply_edits(source,result['edits'])
        self.assertNotIn('sin',after);compile(after,'<test>','exec')
        source='from math import (\n    sqrt, # important\n    sin,\n)\nprint(sqrt(4))\n'
        self.assertFalse(any(p['kind']=='unused-import' for p in actions({'source':source,'line':3},CONTEXT)['actions']))
    def test_alias_exports_dynamic_code_conditional_imports_and_decorators_refuse_names(self):
        sources=['import os as unused\n','import os\n__all__=[]\n','import os\nif True:\n    import sys\n',
                 'import os\nexec("x=1")\n','import os\nimport importlib\n','import os\n@wrapper\ndef f(): pass\n']
        for source in sources:
            with self.subTest(source=source):
                result=actions({'source':source},CONTEXT)
                self.assertTrue(result['message']);self.assertFalse(result['actions'])
    def test_indirect_dynamic_builtin_and_frame_access_refuse_local_rename(self):
        for expression in ('eval','exec','globals','locals','vars','getattr','__builtins__["eval"]',
                           'builtins.eval','sys._getframe().f_locals'):
            with self.subTest(expression=expression):
                source='import builtins\nimport sys\ndef f():\n    old=1\n    dynamic='+expression+'\n    return old\n'
                payload={'source':source,'line':4,'column':5,'new_name':'fresh'}
                result=actions(payload,CONTEXT)
                self.assertFalse(result['rename_available']);self.assertIn('динамическ',result['message'])
                renamed=dispatch({'kind':'code.rename','payload':payload,**CONTEXT})
                self.assertFalse(renamed['actions']);self.assertIn('динамическ',renamed['message'])
    def test_string_annotations_do_not_lose_needed_import(self):
        source='import os\nvalue: "os.PathLike"\n'
        self.assertFalse(actions({'source':source},CONTEXT)['actions'])
    def test_ambiguous_imports_are_separate_explicit_previews(self):
        source='print(sqrt(4))\n';result=actions({'source':source},CONTEXT)
        proposals=[p for p in result['actions'] if p['kind']=='add-import']
        self.assertEqual(len(proposals),2);self.assertTrue(any('cmath' in p['title'] for p in proposals))
        for p in proposals:
            after=apply_edits(source,p['edits']);self.assertIn('import sqrt',after);compile(after,'<test>','exec')
            self.assertEqual(p['source_hash'],source_hash(source));self.assertEqual(p['revision'],7);self.assertTrue(p['diagnostic_id'])
    def test_import_insertion_preserves_shebang_cookie_docstring_future_and_comments(self):
        source='#!/usr/bin/env python\n# coding: utf-8\n"""module docs"""\nfrom __future__ import annotations\n# keep\nx = Path(".")\n'
        p=action(source,'add-import',line=6);after=apply_edits(source,p['edits'])
        self.assertTrue(after.startswith('#!/usr/bin/env python\n# coding: utf-8\n"""module docs"""'))
        self.assertLess(after.index('__future__'),after.index('from pathlib'));self.assertIn('# keep\nx = Path',after)
        self.assertEqual(ast.get_docstring(ast.parse(after)),'module docs')
    def test_misspelled_import_is_corrected_with_references_not_strings(self):
        source='from math import squrt\nprint(squrt(4))\n'
        p=action(source,'correct-import');self.assertEqual(apply_edits(source,p['edits']),'from math import sqrt\nprint(sqrt(4))\n')
    def test_obvious_builtin_and_unique_local_transposition(self):
        source='pritn(1)\n';self.assertEqual(apply_edits(source,action(source,'typo')['edits']),'print(1)\n')
        source='total = 2\nprint(totla)\n';self.assertEqual(apply_edits(source,action(source,'typo',line=2)['edits']),'total = 2\nprint(total)\n')
    def test_explicit_query_at_later_occurrence_is_not_lost_to_global_dedup(self):
        source='pritn(1)\npritn(2)\n';p=action(source,'typo',line=2)
        self.assertEqual(apply_edits(source,p['edits']),'pritn(1)\nprint(2)\n')
    def test_missing_global_diagnostic_does_not_mark_a_same_named_local_parameter(self):
        source='def f(missing):\n    return missing\nprint(missing)\n'
        values=[value for value in diagnose(source) if value['code']=='W101']
        self.assertEqual(len(values),1);self.assertEqual(values[0]['line'],3)
    def test_ambiguous_variable_typo_is_not_guessed(self):
        source='total=1\ntotaly=2\nprint(totl)\n'
        result=actions({'source':source,'line':3},CONTEXT)
        # Only one-edit candidates are considered; a distant name does not
        # turn the one possible correction into an ambiguity.
        self.assertTrue(all(p['kind']=='typo' for p in result['actions']))
        source='value=1\nvalve=2\nprint(valoe)\n'
        self.assertFalse(any(p['kind']=='typo' for p in actions({'source':source,'line':3},CONTEXT)['actions']))
    def test_missing_indent_is_local_compiled_and_previewed(self):
        source='if True:\nprint(1)\nprint(2)\n'
        p=action(source,'indentation',line=2);after=apply_edits(source,p['edits'])
        self.assertEqual(after,'if True:\n    print(1)\nprint(2)\n');compile(after,'<test>','exec')
    def test_trailing_space_fix_preserves_multiline_strings(self):
        source='x=1   \n';p=action(source,'whitespace');self.assertEqual(apply_edits(source,p['edits']),'x=1\n')
        source='x="""first\ntrailing literal   \n"""\n'
        self.assertFalse(actions({'source':source,'line':2},CONTEXT)['actions'])
        source='message = "literal   "   \n';p=action(source,'whitespace');self.assertEqual(apply_edits(source,p['edits']),'message = "literal   "\n')
    def test_diagnostic_ids_are_stable_unique_revision_bound_and_unicode_aware(self):
        source='from math import sin, cos\nстрока="🐍"; print(missing)\n'
        first=analyze({'action':'diagnose','source':source,'editor':CONTEXT['document_id'],'revision':7})['items']
        second=analyze({'action':'diagnose','source':source,'editor':CONTEXT['document_id'],'revision':7})['items']
        self.assertEqual(first,second);self.assertEqual(len({d['diagnostic_id'] for d in first}),len(first))
        later=diagnostics_context(diagnose(source),source,CONTEXT['document_id'],8)
        self.assertNotEqual(first[0]['diagnostic_id'],later[0]['diagnostic_id'])
        issue=next(d for d in first if d['code']=='W101');self.assertEqual(source.split('\n')[1][issue['column']:issue['end_column']],'missing')
    def test_static_analysis_never_executes_source_or_imports_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel=Path(directory)/'executed';source=f'open({str(sentinel)!r},"w").write("bad")\npritn(1)\n'
            result=actions({'source':source,'line':2},CONTEXT);self.assertTrue(result['actions']);self.assertFalse(sentinel.exists())
    def test_limits_and_edit_validation_reject_partial_or_overlapping_changes(self):
        self.assertTrue(actions({'source':'x'*400001},CONTEXT)['limited'])
        with self.assertRaises(ValueError):apply_edits('abc',[{'start':0,'end':2,'text':'x'},{'start':1,'end':3,'text':'y'}])
        with self.assertRaises(ValueError):apply_edits('abc',[{'start':0,'end':4,'text':'x'}])


class RenameTests(unittest.TestCase):
    def rename(self,source,line,column,new):
        result=actions({'source':source,'line':line,'column':column,'new_name':new},CONTEXT,rename=True)
        return apply_edits(source,result['actions'][0]['edits'])
    def test_local_names_only_strings_attributes_and_other_functions_unchanged(self):
        source='def first():\n    old=1\n    print("old", obj.old)\n    return old\ndef second():\n    old=2\n    return old\n'
        after=self.rename(source,2,5,'value')
        self.assertIn('print("old", obj.old)',after);self.assertIn('return value',after)
        self.assertTrue(after.endswith('    old=2\n    return old\n'))
    def test_unicode_and_non_newline_unicode_inside_string_offsets(self):
        source='def f():\n    строка="🐍\u0085text"; старое=1\n    return старое\n'
        after=self.rename(source,3,12,'значение');self.assertIn('значение=1',after);self.assertIn('return значение',after)
        self.assertIn('🐍\u0085text',after)
    def test_closure_reads_update_but_shadowed_inner_bindings_do_not(self):
        source='def f():\n    old=1\n    def read():\n        return old\n    def shadow():\n        old=2\n        return old\n    return old\n'
        after=self.rename(source,2,5,'value');self.assertIn('def read():\n        return value',after)
        self.assertIn('def shadow():\n        old=2\n        return old',after)
    def test_nonlocal_declaration_and_assignment_follow_outer_binding(self):
        source='def f():\n    old=1\n    def inner():\n        nonlocal old\n        old += 1\n    return old\n'
        after=self.rename(source,2,5,'value');self.assertIn('nonlocal value',after);self.assertIn('value += 1',after)
    def test_comprehension_first_iter_uses_outer_scope_and_targets_shadow(self):
        source='def f():\n    old=[1]\n    values=[old for old in old]\n    return old, values\n'
        after=self.rename(source,2,5,'data');self.assertIn('values=[old for old in data]',after);self.assertIn('return data, values',after)
    def test_comprehension_target_rename_does_not_change_outer_name(self):
        source='def f():\n    old=[1]\n    values=[old for old in old]\n    return old, values\n'
        after=self.rename(source,3,21,'item');self.assertIn('values=[item for item in old]',after);self.assertIn('return old, values',after)
    def test_class_body_lookup_and_method_closure_are_not_confused(self):
        source='def f():\n    old=1\n    class C:\n        old=2\n        def method(self):\n            return old\n    return old\n'
        after=self.rename(source,2,5,'value');self.assertIn('        old=2',after);self.assertIn('            return value',after)
    def test_except_and_match_bindings_have_real_token_ranges(self):
        source='def f():\n    try: pass\n    except ValueError as error:\n        print(error)\n'
        after=self.rename(source,3,26,'failure');self.assertIn('as failure',after);self.assertIn('print(failure)',after)
        source='def f(value):\n    match value:\n        case {"key": old}:\n            return old\n'
        after=self.rename(source,4,20,'found');self.assertIn('"key": found',after);self.assertIn('return found',after)
    def test_existing_local_global_capture_and_nested_parameter_capture_are_rejected(self):
        sources=[('def f():\n    old=1\n    value=2\n    return old,value\n',2,5),
                 ('value=2\ndef f():\n    old=1\n    return old,value\n',3,5),
                 ('def f():\n    old=1\n    def inner(value):\n        return old\n    return old\n',2,5)]
        for source,line,col in sources:
            with self.subTest(source=source):
                with self.assertRaises(ValueError):self.rename(source,line,col,'value')
    def test_parameters_globals_invalid_names_and_dynamic_access_refuse(self):
        for source,line,col,new in [('def f(old):\n    return old\n',2,12,'new'),('old=1\nprint(old)',1,1,'new'),
                                    ('def f():\n    old=1\n    return old',2,5,'class'),('def f():\n    old=1\n    return old',2,5,'old')]:
            with self.assertRaises(ValueError):self.rename(source,line,col,new)
        result=dispatch({'kind':'code.rename',**CONTEXT,'payload':{'source':'def f():\n    old=1\n    return locals()\n','line':2,'column':5,'new_name':'value'}})
        self.assertFalse(result['actions']);self.assertIn('динамич',result['message'])
    def test_usages_are_static_scope_aware_and_bounded(self):
        source='def a():\n    old=1\n    return old\ndef b():\n    old=2\n    return old\n'
        result=actions({'source':source,'line':2,'column':5},CONTEXT,usages=True)
        self.assertEqual(len(result['items']),2);self.assertEqual([source[i['start']:i['end']] for i in result['items']],['old','old'])


class CodeActionWorkerTests(unittest.TestCase):
    def test_real_authenticated_worker_returns_context_bound_actions_without_execution(self):
        from expertidle.worker_manager import WorkerManager
        with tempfile.TemporaryDirectory() as directory,WorkerManager() as manager:
            sentinel=Path(directory)/'sentinel';source=f'open({str(sentinel)!r},"w").write("bad")\npritn(1)\n'
            document=uuid.uuid4().hex;identity=manager.submit('code.actions',{'source':source,'line':2,'column':2},project_id='static-test',document_id=document,revision=9)
            events=[];end=time.monotonic()+8
            while time.monotonic()<end and not any(e.message.get('status') in ('completed','failed') for e in events):events.extend(manager.drain());time.sleep(.01)
            terminal=next(e.message for e in events if e.message.get('status') in ('completed','failed'))
            self.assertEqual(terminal['status'],'completed');self.assertEqual(terminal['request_id'],identity)
            self.assertEqual(terminal['payload']['actions'][0]['document_id'],document)
            self.assertEqual(terminal['payload']['actions'][0]['revision'],9);self.assertFalse(sentinel.exists())


if __name__=='__main__':unittest.main()
