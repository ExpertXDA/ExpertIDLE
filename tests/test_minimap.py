"""Compact overview geometry, event accounting and owned source-buffer lifetime."""
import base64
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from expertidle.minimap_index import LAYERS,MAX_BINS,geometry,line_at,index,decode,RECORD
from expertidle.minimap_source import SourceBuffer,read


class OverviewTests(unittest.TestCase):
    def test_navigation_reaches_both_ends_for_any_document_size(self):
        for lines in (1,10,1000,10000,100000,1000000):
            for height in (1,30,760,2000):
                for dpr in (1,1.25,1.5,1.75,2,2.5):
                    plot,bins=geometry(height,lines,dpr)
                    self.assertTrue(1<=bins<=MAX_BINS);self.assertEqual(line_at(6,height,lines),1)
                    self.assertEqual(line_at(6+plot,height,lines),lines)
                    middle=line_at(6+plot/2,height,lines);self.assertLessEqual(abs(middle-lines/2),1)
    def test_100k_lines_have_bounded_code_rows_and_end_of_file(self):
        source='value=1\n'*99999+'# end';events=[b'']*len(LAYERS)
        result=index(source,events,100000,1000);code,counts=decode(result)
        self.assertEqual(len(code),3000);self.assertEqual(len(counts),10000)
        self.assertTrue(code[-1]);self.assertTrue(result['code']);self.assertLess(len(json.dumps(result)),120000)
    def test_grouped_collisions_keep_every_count_in_independent_layers(self):
        events=[]
        for kind in LAYERS:events.append(RECORD.pack(500,1)*10000)
        result=index('\n'*999,events,1000,100);code,counts=decode(result)
        self.assertEqual(result['totals'],[10000]*len(LAYERS))
        for layer in range(len(LAYERS)):
            self.assertEqual(sum(counts[layer*100:(layer+1)*100]),10000)
            self.assertEqual(sum(bool(n) for n in counts[layer*100:(layer+1)*100]),1)
    def test_hotspot_weights_do_not_overflow_32_bits(self):
        events=[b'']*len(LAYERS);events[-1]=RECORD.pack(1,0xffffffff)*2
        result=index('x=1',events,1,1);_,counts=decode(result)
        self.assertEqual(counts[-1],0x1fffffffe)
    def test_invalid_and_deleted_lines_are_discarded_not_clamped_to_other_code(self):
        events=[RECORD.pack(0,1)+RECORD.pack(10,1)+RECORD.pack(1,0)+RECORD.pack(2,1)]+[b'']*9
        result=index('a\nb',events,2,2)
        self.assertEqual(result['discarded'],3);self.assertEqual(result['totals'][0],1)
    def test_aggregate_keyword_and_plain_text_are_not_lost_behind_comments(self):
        result=index('# comment\nvalue=1\ndef f():pass',[b'']*10,3,1);code,_=decode(result)
        self.assertEqual(code[-1],7)
    def test_all_search_hits_are_counted_without_a_match_list_or_5000_limit(self):
        source='value="foo foo"\n'*10000;spec={'needle':'foo','case':False,'whole':False,'regex':False}
        result=index(source,[b'']*10,10001,500,search=spec);_,counts=decode(result)
        self.assertEqual(result['totals'][2],20000);self.assertTrue(result['search_complete'])
        self.assertEqual(sum(counts[2*500:3*500]),20000);self.assertLess(len(json.dumps(result)),100000)
        self.assertGreater(counts[3*500-1],0)
    def test_search_uses_native_blocks_for_soft_line_breaks_and_normalizes_nbsp(self):
        source='foo\u2028foo\nfoo\u00a0foo\nxfoo\n'
        spec={'needle':'^foo','case':True,'whole':False,'regex':True}
        result=index(source,[b'']*10,4,4,search=spec);_,counts=decode(result)
        self.assertEqual(list(counts[8:12]),[2,1,0,0])
        spec.update(needle='foo',whole=True,regex=False)
        result=index(source,[b'']*10,4,4,search=spec);self.assertEqual(result['totals'][2],4)
    def test_marker_only_skips_code_layout_and_rejects_bad_search_metadata(self):
        result=index('',[b'']*10,100,10,markers_only=True);code,_=decode(result);self.assertFalse(any(code))
        for search in ({},{'needle':'foo','case':'yes','whole':False,'regex':False},{'needle':'foo','case':False,'whole':False,'regex':False,'execute':True}):
            with self.subTest(search=search),self.assertRaises(ValueError):index('foo',[b'']*10,1,1,search=search)
    def test_unicode_non_lf_characters_and_long_lines(self):
        source='label="🐍\u0085value"\n'+' '*10000+'def f():pass\n'
        result=index(source,[b'']*10,3,3);code,_=decode(result)
        self.assertEqual(code[3],47);self.assertEqual(code[5],4)
    def test_rejects_wrong_counts_corrupt_rows_and_oversized_buffers(self):
        with self.assertRaises(ValueError):index('a\nb',[b'']*10,1,100)
        with self.assertRaises(ValueError):index('a',[b'']*10,1,MAX_BINS+1)
        with self.assertRaises(ValueError):index('a',[b'x']+[b'']*9,1,1)
        result=index('a',[b'']*10,1,1)
        for key,value in [('bins',False),('code','x'),('events','A'*500000),('code',base64.b64encode(bytes([64,0,7])).decode())]:
            with self.subTest(key=key),self.assertRaises(ValueError):decode({**result,key:value})


class OverviewBufferTests(unittest.TestCase):
    def test_partial_source_keeps_full_document_geometry_and_end_markers(self):
        from unittest.mock import patch
        with patch('expertidle.minimap_source.MAX_CHARACTERS',16),SourceBuffer('x=1\n'*100,{'error':[(100,1)]}) as buffer:
            source,events=read(buffer.description);self.assertTrue(buffer.description['partial'])
            result=index(source,events,101,100,partial=True);_,counts=decode(result)
            self.assertEqual(result['lines'],101);self.assertTrue(result['partial']);self.assertEqual(sum(counts[:100]),1)
            self.assertEqual(line_at(1000,760,101),101)
    def test_layer_settings_survive_reload_and_reject_non_boolean_unknown_fields(self):
        from expertidle.storage import Settings
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(Path(directory));settings.data['minimap_layers']={'git':False,'diagnostics':True,'code':'false','unknown':False}
            settings.save();loaded=Settings(Path(directory))
            self.assertEqual(loaded.data['minimap_layers'],{'git':False,'diagnostics':True})
    def test_unicode_roundtrip_empty_input_and_cleanup(self):
        from multiprocessing.shared_memory import SharedMemory
        for source in ('','label="🐍 Привет"\n'):
            buffer=SourceBuffer(source,{'error':[(1,2)],'trace':[(1,99)]});description=buffer.description
            text,events=read(description);self.assertEqual(text,source)
            self.assertEqual(events[0],RECORD.pack(1,2));self.assertEqual(events[-1],RECORD.pack(1,99))
            buffer.close();buffer.close()
            with self.assertRaises(FileNotFoundError):SharedMemory(name=description['name'])
    def test_mutated_data_and_untrusted_descriptors_are_rejected(self):
        with SourceBuffer('value=1',{}) as buffer:
            for changes in ({'name':'arbitrary-map'},{'bytes':-1},{'source_bytes':True},{'counts':[1000001]*10},{'sha256':'bad'},{'partial':1}):
                with self.subTest(changes=changes),self.assertRaises(ValueError):read({**buffer.description,**changes})
            buffer.memory.buf[0]=ord('x')
            with self.assertRaisesRegex(ValueError,'changed'):read(buffer.description)
    def test_real_owned_worker_indexes_megabyte_source_with_tiny_json_and_no_execution(self):
        from expertidle.worker_manager import WorkerManager,WorkerLimits
        with tempfile.TemporaryDirectory() as directory:
            sentinel=Path(directory)/'executed'
            source=f'open({str(sentinel)!r},"w").write("bad")\n'+'value = 1\n'*100000
            with SourceBuffer(source,{'error':[(99999,1)],'git_added':[(99999,1)]}) as buffer,WorkerManager(limits=WorkerLimits(max_workers=1)) as manager:
                payload={'buffer':buffer.description,'lines':source.count('\n')+1,'bins':1000}
                self.assertLess(len(json.dumps(payload)),1000)
                identity=manager.submit('minimap.index',payload,project_id='overview-test',document_id=uuid.uuid4().hex,revision=3)
                events=[];end=time.monotonic()+10
                while time.monotonic()<end and not any(e.message.get('status') in ('completed','failed') for e in events):events.extend(manager.drain());time.sleep(.01)
                terminal=next(e for e in events if e.message.get('status') in ('completed','failed'))
                self.assertEqual(terminal.message['status'],'completed',terminal.message);self.assertEqual(terminal.message['request_id'],identity)
                result=terminal.message['payload'];decode(result);self.assertEqual(result['totals'][0],1)
                self.assertEqual(result['totals'][5],1);self.assertFalse(sentinel.exists())


if __name__=='__main__':unittest.main()
