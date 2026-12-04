import unittest
from expertidle.console_logic import next_indent,enter_action,align_clause,History,strip_prompts
from expertidle.shell_assist import complete,calltip

class ConsoleLogicTests(unittest.TestCase):
    def test_suite_indent(self):self.assertEqual(next_indent('for i in range(3):'),'    ')
    def test_nested_indent(self):self.assertEqual(next_indent('for i in range(3):\n    if i:'),'        ')
    def test_comment_colon_does_not_indent(self):self.assertEqual(next_indent('x = 2 # comment:'),'')
    def test_header_with_comment(self):self.assertEqual(next_indent('if True: # note'),'    ')
    def test_string_colon(self):self.assertEqual(next_indent("x = 'colon:'"),'')
    def test_triple_quote_preserves_content(self):self.assertEqual(next_indent('s = """hello\n    text'),'')
    def test_brackets_align(self):self.assertEqual(next_indent('values = [1,'),'          ')
    def test_empty_bracket_indent(self):self.assertEqual(next_indent('values = ['),'    ')
    def test_closed_brackets_restore_indent(self):self.assertEqual(next_indent('values = [\n    1\n]'),'')
    def test_comment_brackets_ignored(self):self.assertEqual(next_indent('x=2 # ['),'')
    def test_return_dedent(self):self.assertEqual(next_indent('def f():\n    return 1'),'')
    def test_width_two(self):self.assertEqual(next_indent('if True:',2),'  ')
    def test_simple_statement_submits(self):self.assertTrue(enter_action('2+2').submit)
    def test_header_waits(self):self.assertFalse(enter_action('for i in range(2):').submit)
    def test_body_waits_for_empty_line(self):self.assertFalse(enter_action('for i in range(2):\n    print(i)').submit)
    def test_blank_autoindent_submits(self):self.assertTrue(enter_action('for i in range(2):\n    print(i)\n    ').submit)
    def test_incomplete_parentheses_do_not_submit(self):self.assertFalse(enter_action('print(\n    ').submit)
    def test_invalid_code_is_sent_for_python_diagnostic(self):self.assertTrue(enter_action('1 + * 2').submit)
    def test_force_submission(self):self.assertTrue(enter_action('if True:\n    x=1',force=True).submit)
    def test_complete_bracket_expression(self):self.assertTrue(enter_action('(\n 1+2\n)').submit)
    def test_else_aligns(self):self.assertEqual(align_clause('if x:\n    y=1\n    else:'),'if x:\n    y=1\nelse:')
    def test_inner_else_aligns_to_inner_if(self):self.assertEqual(align_clause('if x:\n    if y:\n        a=1\n        else:'),'if x:\n    if y:\n        a=1\n    else:')
    def test_explicit_outer_else_is_preserved(self):self.assertEqual(align_clause('if x:\n    if y:\n        a=1\nelse:'),'if x:\n    if y:\n        a=1\nelse:')
    def test_except_aligns(self):self.assertEqual(align_clause('try:\n    f()\n    except ValueError:'),'try:\n    f()\nexcept ValueError:')
    def test_case_indent(self):self.assertEqual(next_indent('match x:\n    case 1:'),'        ')
    def test_history_restores_draft(self):
        h=History(['a','b']);self.assertEqual(h.move(-1,'draft'),'b');self.assertEqual(h.move(-1,'b'),'a');self.assertEqual(h.move(1,'a'),'b');self.assertEqual(h.move(1,'b'),'draft')
    def test_history_bounded_and_deduplicated(self):
        h=History(limit=2)
        for x in ['a','a','b','c']:h.add(x)
        self.assertEqual(h.entries,['b','c'])
    def test_prompts_removed_not_indentation(self):self.assertEqual(strip_prompts('>>> if True:\n...     x=1'),'if True:\n    x=1')
    def test_arbitrary_paste_is_not_rewritten(self):self.assertEqual(strip_prompts('x=">>> 1"'),'x=">>> 1"')
    def test_live_builtin_completion(self):self.assertIn('print',[x['name'] for x in complete('pri',3,{})])
    def test_live_variable_completion(self):self.assertIn('example',[x['name'] for x in complete('ex',2,{'example':3})])
    def test_live_list_methods(self):self.assertIn('append',[x['name'] for x in complete('values.ap',9,{'values':[]})])
    def test_custom_properties_not_evaluated(self):
        class Trap:
            @property
            def boom(self):raise AssertionError('property executed')
            def __dir__(self):raise AssertionError('__dir__ executed')
        self.assertIn('boom',[x['name'] for x in complete('x.b',3,{'x':Trap()})]);self.assertEqual(complete('x.boom.a',8,{'x':Trap()}),[])
    def test_instance_fields_safely_listed(self):
        class Item:pass
        x=Item();x.value=1
        self.assertIn('value',[r['name'] for r in complete('x.va',4,{'x':x})])
    def test_calltip_function(self):
        def example(a,b=1):pass
        self.assertIn('example(a, b)',calltip('example(',8,{'example':example}))
    def test_calltip_cannot_eval_expression(self):self.assertEqual(calltip('__import__("os").system(',23,{}),'')

if __name__=='__main__':unittest.main()
