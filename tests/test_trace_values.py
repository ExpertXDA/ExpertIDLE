"""Recorder snapshots must stay detached, bounded and free of user callbacks."""
import gc
import json
import math
import unittest
import weakref
from expertidle.trace_values import ValueLimits,snapshot,snapshot_locals,exception_snapshot
from expertidle.worker_protocol import validate_data


class TraceValuesTests(unittest.TestCase):
    def test_primitives_keep_type_and_json_handles_nonfinite_and_large_int(self):
        for value,kind in ((None,'none'),(True,'bool'),(123,'int'),(1.25,'float'),
                           (float('inf'),'float'),(float('nan'),'float'),(2+3j,'complex'),
                           ('Привет 🦎','str'),(b'\x00\xff','bytes')):
            node=snapshot(value);self.assertEqual(node['kind'],kind);validate_data(node)
            json.dumps(node,allow_nan=False)
        self.assertEqual(snapshot(123)['value'],'123')
        self.assertEqual(snapshot(1<<1000000)['bits'],1000001)
        self.assertTrue(snapshot(1<<1000000)['truncated'])

    def test_hostile_object_metaclass_and_builtin_subclasses_are_never_called(self):
        calls=[]
        def fail(*args,**kwargs):calls.append('called');raise AssertionError('User method called')
        class Meta(type):
            __getattribute__=fail
            __eq__=fail
            __hash__=fail
            @property
            def __name__(cls):return fail()
        class Hostile(metaclass=Meta):
            __repr__=__str__=__iter__=__len__=__getitem__=__eq__=__getattribute__=fail
        class EvilList(list):
            __repr__=__iter__=__len__=__getitem__=fail
        obj=Hostile();self.assertEqual(snapshot(obj),{'kind':'object','type':'Hostile'})
        self.assertEqual(snapshot(EvilList([1,2]))['kind'],'object')
        self.assertEqual(calls,[])

    def test_type_name_str_subclass_does_not_override_slice_or_encoding(self):
        class Name(str):
            def __getitem__(self,key):raise AssertionError('name slice')
            def encode(self,*args,**kwargs):raise AssertionError('name encode')
        class Named:pass
        Named.__name__=Name('Named')
        self.assertEqual(snapshot(Named())['type'],'Named')

    def test_dict_keys_and_unknown_children_never_call_repr_or_comparison(self):
        class Key:
            def __repr__(self):raise AssertionError('repr')
            def __eq__(self,other):raise AssertionError('eq')
            __hash__=object.__hash__
        data={Key():[Key()]};node=snapshot(data)
        self.assertEqual(node['items'][0][0],{'kind':'object','type':'Key'})
        self.assertEqual(node['items'][0][1]['items'][0]['kind'],'object')

    def test_cycles_and_shared_container_identity_are_snapshot_local(self):
        data=[];data.append(data);node=snapshot(data)
        self.assertEqual(node['items'],[{'kind':'reference','ref':node['ref']}])
        shared=[1];node=snapshot([shared,shared])
        self.assertEqual(node['items'][1]['ref'],node['items'][0]['ref'])
        self.assertEqual(snapshot(shared)['ref'],1)

    def test_depth_items_nodes_and_bytes_are_all_bounded(self):
        data=[[[['🦎'*1000]*50]*50]*50]*50
        for byte_limit in (512,1024,4096,65536):
            limits=ValueLimits(bytes=byte_limit,nodes=32)
            for result in (snapshot(data,limits),snapshot_locals({'x'+str(i):data for i in range(200)},limits)):
                encoded=json.dumps(result,ensure_ascii=True,separators=(',',':')).encode('ascii')
                self.assertLessEqual(len(encoded),byte_limit);validate_data(result)
        self.assertEqual(snapshot([1],ValueLimits(depth=0))['reason'],'depth')
        self.assertEqual(snapshot(list(range(1000000)))['reason'],'items')
        self.assertEqual(snapshot([[] for _ in range(100)],ValueLimits(nodes=8))['reason'],'nodes')

    def test_locals_have_one_shared_budget_and_limit_scanning_hidden_keys(self):
        node=snapshot_locals({'__x'+str(i):i for i in range(100000)})
        self.assertEqual(node['reason'],'scan');self.assertFalse(node['values'])
        node=snapshot_locals({str(i):i for i in range(1000)})
        self.assertEqual(len(node['values']),64);self.assertEqual(node['reason'],'variables')
        with self.assertRaises(TypeError):snapshot_locals([])

    def test_detached_values_release_live_objects_and_do_not_follow_mutation(self):
        class List(list):pass
        live=List([1]);reference=weakref.ref(live);node=snapshot(live)
        del live;gc.collect();self.assertIsNone(reference());self.assertEqual(node['kind'],'object')
        data=[{'x':1}];node=snapshot(data);data[0]['x']=2
        self.assertEqual(node['items'][0]['items'][0][1]['value'],'1')

    def test_strings_and_bytes_truncate_before_encoding_large_values(self):
        node=snapshot('🦎'*1000000);self.assertEqual(len(node['value']),512);self.assertEqual(node['size'],1000000)
        node=snapshot(b'x'*1000000);self.assertEqual(len(node['value']),1024);self.assertTrue(node['truncated'])
        node=snapshot('\ud800');validate_data(node);self.assertEqual(node['value'],'?')

    def test_limits_reject_bools_nonfinite_and_out_of_range(self):
        for key,value in (('depth',True),('depth',6),('bytes',511),('items',0),('nodes',math.inf)):
            with self.assertRaises(ValueError):ValueLimits(**{key:value})

    def test_mixed_wide_snapshots_respect_actual_encoded_byte_budget(self):
        import random
        rng=random.Random(414)
        choices=[None,True,1<<1499,1<<1000000,float('nan'),'🦎'*2048,b'\xff'*2048,object()]
        for _ in range(120):
            value=[rng.choice(choices) for _ in range(rng.randrange(1,101))]
            value={'name'+str(i):value[:] for i in range(rng.randrange(1,40))}
            limits=ValueLimits(bytes=rng.choice((512,1024,4096,16384)),nodes=rng.choice((8,32,512)))
            for result in (snapshot(value,limits),snapshot_locals(value,limits)):
                self.assertLessEqual(len(json.dumps(result,ensure_ascii=True,separators=(',',':')).encode('ascii')),limits.bytes)
                validate_data(result)

    def test_exception_arguments_bypass_custom_properties_and_nested_repr(self):
        class Private:
            def __repr__(self):raise AssertionError('repr')
        class Error(Exception):
            @property
            def args(self):raise AssertionError('args property')
            def __str__(self):raise AssertionError('str')
        result=exception_snapshot(Error('message',Private()))
        self.assertEqual(result['type'],'Error')
        self.assertEqual(result['arguments']['items'][0]['value'],'message')
        self.assertEqual(result['arguments']['items'][1],{'kind':'object','type':'Private'})


if __name__=='__main__':unittest.main()
