"""Literal snippet schema, budgets, persistence, indentation and safety."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from expertidle.snippets import (builtins, render, validate_snippet, decode_bundle,
                                encode_bundle, SnippetStore, MAX_BYTES)


def user_snippet(identity='user-example', body='${1}', defaults=((1, 'value'),)):
    return {'id':identity,'title':'Пример 🐍','scope':'python','description':'Локальный шаблон',
            'body':body,'placeholders':[{'id':n,'default':text} for n,text in defaults],
            'min_python':[3,11],'source':'user'}


class SnippetTests(unittest.TestCase):
    def test_batch_utf16_boundaries_match_individual_offsets(self):
        from expertidle.syntax import qt_offset,qt_offsets
        text=('код 🐍 и emoji 🐈\n'*100)+'\ud800'
        positions=list(range(0,len(text),7))+[0,len(text),5,5]
        self.assertEqual(qt_offsets(text,positions),{p:qt_offset(text,p) for p in positions})
        with self.assertRaises(ValueError):qt_offsets(text,[-1])
    def test_catalog_has_required_templates_and_copies_are_independent(self):
        items=builtins();self.assertEqual(len(items),17)
        self.assertTrue({'if','elif','else','for','while','def','async-def','class','try','with','match',
                         'main','list-comprehension','dict-comprehension','unittest','function','docstring'} <= {i['id'] for i in items})
        items[0]['body']='damaged';self.assertNotEqual(builtins()[0]['body'],'damaged')

    def test_standalone_builtins_compile_and_match_version_is_explicit(self):
        for item in builtins():
            with self.subTest(item=item['id']):
                text=render(item).text
                if item['id']=='elif':text='if False:\n    pass\n'+text
                elif item['id']=='else':text='if False:\n    pass\n'+text
                compile(text,'<snippet>','exec')
        self.assertEqual(next(i for i in builtins() if i['id']=='match')['min_python'],[3,10])

    def test_indent_and_unicode_offsets_select_exact_defaults(self):
        item=user_snippet(body='if ${1}:\n\t${2}\n${0}',defaults=((1,'готово 🐍'),(2,'print("да")'),(0,'')))
        result=render(item,indent='  ',indent_width=2)
        self.assertEqual(result.text,'if готово 🐍:\n    print("да")\n  ')
        self.assertEqual([result.text[a:b] for _,a,b in result.fields],['готово 🐍','print("да")'])
        self.assertEqual(result.final,len(result.text))

    def test_multiline_default_inherits_marker_indentation(self):
        item=user_snippet(body='if True:\n\t${1}',defaults=((1,'one()\nif True:\n\ttwo()'),))
        self.assertEqual(render(item,indent_width=2).text,'if True:\n  one()\n  if True:\n    two()')

    def test_default_is_literal_not_recursively_expanded(self):
        item=user_snippet(defaults=((1,'${__import__("os")}'),))
        self.assertEqual(render(item).text,'${__import__("os")}')

    def test_repeated_markers_share_identity_and_final_is_separate(self):
        result=render(user_snippet(body='${1} = ${1}\n${0}',defaults=((1,'имя 🐍'),(0,''))))
        self.assertEqual([identity for identity,_,_ in result.fields],[1,1])
        self.assertEqual([result.text[a:b] for _,a,b in result.fields],['имя 🐍','имя 🐍'])

    def test_bundle_roundtrip_and_profile_mutations_preserve_builtins(self):
        item=user_snippet()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);store=SnippetStore(root/'profile');store.upsert(item)
            self.assertEqual(SnippetStore(root/'profile').users,[item])
            target=root/'export.json';store.export_file(target)
            imported=SnippetStore(root/'other');imported.import_file(target)
            self.assertEqual(imported.users,[item])
            with self.assertRaises(ValueError):imported.import_file(target)
            with self.assertRaises(ValueError):store.delete('if')
            with self.assertRaises(ValueError):store.upsert(dict(item,id='if'))
            store.delete(item['id']);self.assertEqual(store.users,[])
            self.assertEqual(len(store.all()),17)
        self.assertEqual(decode_bundle(encode_bundle([item])),[item])

    def test_reject_unknown_fields_executable_markers_duplicate_ids_and_sources(self):
        item=user_snippet()
        cases=[dict(item,command='run'),dict(item,body='${__import__("os").system("bad")}'),
               dict(item,body='${2}'),dict(item,source='built-in'),dict(item,min_python=[True,11]),
               dict(item,placeholders=[{'id':1,'default':'x'},{'id':1,'default':'y'}]),
               dict(item,body='a\r\nb'),dict(item,body='\ud800')]
        for bad in cases:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):decode_bundle(json.dumps({'version':1,'snippets':[bad]}).encode())
        with self.assertRaises(ValueError):decode_bundle(encode_bundle([item,item]))

    def test_reject_oversized_deep_duplicate_keys_and_nan_before_unbounded_work(self):
        for raw in (b' '*(MAX_BYTES+1),b'['*10000+b'0'+b']'*10000,
                    b'{"version":1,"version":1,"snippets":[]}',b'{"version":NaN,"snippets":[]}'):
            with self.assertRaises(ValueError):decode_bundle(raw)
        with self.assertRaises(ValueError):render(user_snippet(body=' '*12000+'${1}',defaults=((1,'\n'*1000),)))
        with self.assertRaises(ValueError):render(user_snippet(body='${1}'*65))

    def test_failed_import_or_write_does_not_mutate_existing_profile(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);store=SnippetStore(root);store.upsert(user_snippet());before=store.path.read_bytes()
            bad=root/'bad.json';bad.write_text('{"version":2}',encoding='utf-8')
            with self.assertRaises(ValueError):store.import_file(bad)
            with patch('expertidle.storage.atomic_write',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):store.delete('user-example')
            self.assertEqual(store.path.read_bytes(),before);self.assertEqual(len(store.users),1)

    def test_malformed_profile_is_retained_and_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'snippets-v1.json';path.write_text('broken',encoding='utf-8')
            store=SnippetStore(Path(directory))
            self.assertEqual(len(store.all()),17);self.assertTrue(store.error)
            self.assertEqual(path.read_text(encoding='utf-8'),'broken')
            with self.assertRaises(ValueError):store.upsert(user_snippet())
            backup=store.recover();self.assertEqual(backup.parent,path.parent)
            self.assertEqual(backup.read_text(encoding='utf-8'),'broken');self.assertEqual(SnippetStore(Path(directory)).users,[])
            store.upsert(user_snippet());self.assertEqual(len(store.users),1)

    def test_external_edit_is_not_overwritten_and_reload_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            store=SnippetStore(Path(directory));store.upsert(user_snippet())
            external=user_snippet(identity='external',body='outside',defaults=())
            raw=encode_bundle([external]);store.path.write_bytes(raw)
            with self.assertRaises(ValueError):store.delete('user-example')
            self.assertEqual(store.path.read_bytes(),raw)
            store.reload();self.assertEqual(store.users,[external])
    def test_failed_corrupt_recovery_restores_original_bytes(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'snippets-v1.json';path.write_bytes(b'broken original')
            store=SnippetStore(root)
            with patch('expertidle.storage.atomic_write',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):store.recover()
            self.assertEqual(path.read_bytes(),b'broken original');self.assertTrue(store.error)


if __name__=='__main__':unittest.main()
