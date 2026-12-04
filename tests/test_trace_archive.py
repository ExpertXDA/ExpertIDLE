"""Actual ZIP import/export; corrupt and executable resources never reach code."""
import hashlib
import json
from pathlib import Path
import stat
import struct
import tempfile
import unittest
import uuid
import warnings
import zipfile

from expertidle.trace_archive import save_trace,load_trace,MAX_ARCHIVE_BYTES
from expertidle.trace_data import TraceStore,TraceFormatError
from expertidle.trace_recorder import Recorder


class TraceArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE архив тест ');self.root=Path(self.temp.name)
        self.source='def f(v):\n return v*2\nx=f(3)\n';self.path=self.root/'запись.eidtrace'
        recorder=Recorder(self.root)
        with recorder:exec(compile(self.source,str(self.root/'пример.py'),'exec'),{'__name__':'__main__'})
        self.store=TraceStore(uuid.uuid4().hex,{'пример.py':self.source})
        for raw in recorder.events:self.store.append(raw)
        self.store.finish({**recorder.summary(),'python':'3.13','platform':'win32','program_status':'completed'})
    def tearDown(self):self.temp.cleanup()
    def save(self):save_trace(self.path,self.store,allow_private=True)
    def entries(self):
        with zipfile.ZipFile(self.path) as archive:return {i.filename:archive.read(i) for i in archive.infolist()}
    def write(self,entries):
        with zipfile.ZipFile(self.path,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            for name,raw in entries.items():archive.writestr(name,raw)
    def edit(self,change):
        entries=self.entries();manifest=json.loads(entries['manifest.json']);change(manifest,entries)
        entries['manifest.json']=json.dumps(manifest).encode();self.write(entries)

    def test_real_roundtrip_preserves_events_sources_stack_and_context(self):
        context={'document_id':uuid.uuid4().hex,'revision':7,'arguments':['с пробелом','🦎']}
        save_trace(self.path,self.store,allow_private=True,context=context)
        restored=load_trace(self.path)
        self.assertEqual(restored.run_id,self.store.run_id);self.assertEqual(restored.sources,self.store.sources)
        self.assertEqual(list(restored.raw),list(self.store.raw));self.assertEqual(restored.context,context)
        self.assertEqual(restored.stack(4),self.store.stack(4))

    def test_import_replay_and_source_preview_never_run_user_source(self):
        sentinel=self.root/'executed'
        self.store.sources['пример.py']='open('+repr(str(sentinel))+',"w").write("bad")\n'
        self.save();restored=load_trace(self.path)
        for index in range(len(restored)):restored.event(index);restored.stack(index)
        self.assertIn('open(',restored.sources['пример.py']);self.assertFalse(sentinel.exists())

    def test_export_requires_privacy_confirmation_and_never_overwrites_by_default(self):
        with self.assertRaises(PermissionError):save_trace(self.path,self.store)
        self.assertFalse(self.path.exists());self.path.write_bytes(b'original')
        with self.assertRaises(FileExistsError):save_trace(self.path,self.store,allow_private=True)
        self.assertEqual(self.path.read_bytes(),b'original')
        self.assertFalse(list(self.root.glob('.eidtrace-*.tmp')))
        save_trace(self.path,self.store,allow_private=True,replace=True);self.assertGreater(len(load_trace(self.path)),0)

    def test_unknown_executable_resources_and_zip_slip_are_rejected_without_extraction(self):
        self.save();original=self.entries()
        for name in ('../escape.py','/absolute.py','C:/evil.py','sources/../../evil.py','payload.py','manifest.json.exe'):
            self.write({**original,name:b'raise RuntimeError()'})
            with self.subTest(name=name),self.assertRaises(TraceFormatError):load_trace(self.path)
        self.assertFalse((self.root.parent/'escape.py').exists())

    def test_duplicate_zip_names_and_symlink_resources_are_rejected(self):
        self.save();entries=self.entries()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',UserWarning)
            with zipfile.ZipFile(self.path,'w') as archive:
                for name,raw in entries.items():archive.writestr(name,raw)
                archive.writestr('events.jsonl',entries['events.jsonl'])
        with self.assertRaises(TraceFormatError):load_trace(self.path)
        with zipfile.ZipFile(self.path,'w') as archive:
            for name,raw in entries.items():
                info=zipfile.ZipInfo(name);info.create_system=3
                info.external_attr=((stat.S_IFLNK|0o777)<<16) if name=='events.jsonl' else 0
                archive.writestr(info,raw)
        with self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_source_and_event_hash_corruption_are_detected(self):
        for resource in ('events.jsonl','source'):
            self.path.unlink(missing_ok=True);self.save();entries=self.entries()
            key=resource if resource=='events.jsonl' else next(n for n in entries if n.startswith('sources/'))
            raw=bytearray(entries[key]);raw[-2]^=1;entries[key]=bytes(raw);self.write(entries)
            with self.subTest(resource=resource),self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_deep_duplicate_and_unknown_version_manifests_are_rejected(self):
        self.save();entries=self.entries()
        for raw in (b'{"version":1,"version":1}',b'['*10000+b']'*10000):
            self.write({**entries,'manifest.json':raw})
            with self.assertRaises(TraceFormatError):load_trace(self.path)
        self.write(entries);self.edit(lambda m,e:m.update(version=2))
        with self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_size_bombs_and_huge_central_directory_are_rejected_before_materializing(self):
        self.save();data=bytearray(self.path.read_bytes())
        struct.pack_into('<H',data,len(data)-22+8,65535);struct.pack_into('<H',data,len(data)-22+10,65535)
        self.path.write_bytes(data)
        with self.assertRaises(TraceFormatError):load_trace(self.path)
        with zipfile.ZipFile(self.path,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('manifest.json',b'{}');archive.writestr('events.jsonl',b'0'*(MAX_ARCHIVE_BYTES+1))
        self.assertLess(self.path.stat().st_size,100000)
        with self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_event_semantics_checked_even_with_recomputed_valid_hash(self):
        self.save()
        def corrupt(m,e):
            lines=e['events.jsonl'].splitlines();event=json.loads(lines[1]);event['frame_id']=999
            lines[1]=json.dumps(event).encode();raw=b'\n'.join(lines)+b'\n';e['events.jsonl']=raw
            m['events'].update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        self.edit(corrupt)
        with self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_partial_cancelled_trace_and_empty_syntax_error_trace_roundtrip(self):
        prefix=TraceStore(uuid.uuid4().hex,{'пример.py':self.source});prefix.append(self.store.raw[0]);prefix.finish(terminal='cancelled')
        save_trace(self.path,prefix,allow_private=True);loaded=load_trace(self.path)
        self.assertTrue(loaded.partial);self.assertEqual(loaded.reason,'cancelled');self.assertEqual(len(loaded),1)
        self.path.unlink();empty=TraceStore(uuid.uuid4().hex,{'пример.py':'if :\n'})
        empty.finish({'event_count':0,'partial_trace':False,'program_status':'error'})
        save_trace(self.path,empty,allow_private=True);self.assertEqual(len(load_trace(self.path)),0)

    def test_source_manifest_path_count_and_thread_mismatch_are_rejected(self):
        self.save();original=self.entries()
        changes=[lambda m,e:m['sources'].update({'../outside.py':next(iter(m['sources'].values()))}),
                 lambda m,e:m['events'].update(count=999),
                 lambda m,e:m['summary'].update(thread_id=999)]
        for change in changes:
            self.write(original);self.edit(change)
            with self.assertRaises(TraceFormatError):load_trace(self.path)

    def test_import_memory_limit_rejects_instead_of_silently_truncating(self):
        self.store.sources['пример.py']='x'*1100000;self.save()
        with self.assertRaises(ValueError):load_trace(self.path,max_memory=1024*1024)

    def test_syntax_error_details_survive_without_an_execution_event(self):
        empty=TraceStore(uuid.uuid4().hex,{'пример.py':'if :\n'})
        empty.finish({'event_count':0,'partial_trace':False,'program_status':'error',
            'exception':{'type':'SyntaxError','value':{'kind':'object','type':'SyntaxError'},
                'arguments':{'kind':'tuple','ref':1,'size':1,'items':[{'kind':'str','value':'invalid syntax','size':14,'truncated':False}],'truncated':False},
                'syntax_line':1,'frames':[]}})
        save_trace(self.path,empty,allow_private=True);loaded=load_trace(self.path)
        self.assertEqual(loaded.summary['exception']['syntax_line'],1)
        self.assertEqual(loaded.summary['exception']['arguments']['items'][0]['value'],'invalid syntax')


if __name__=='__main__':unittest.main()
