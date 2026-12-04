"""Bounded, detached recorded-state values. Never invoke application protocols.

Only exact builtin containers are visited. Budget estimates deliberately exceed
compact ensure_ascii JSON size, including keys, delimiters and truncation tags.
There are no Qt imports, threads, persistent object handles or global hooks.
"""
from __future__ import annotations

from dataclasses import dataclass
import itertools
import json


@dataclass(frozen=True)
class ValueLimits:
    depth: int = 3
    items: int = 50
    string: int = 512
    variables: int = 64
    nodes: int = 512
    bytes: int = 64 * 1024

    def __post_init__(self):
        for name,low,high in (('depth',0,5),('items',1,100),('string',16,2048),
                              ('variables',1,128),('nodes',8,2048),('bytes',512,256*1024)):
            value=getattr(self,name)
            if type(value) is not int or not low<=value<=high:
                raise ValueError('Invalid snapshot limit: '+name)


class _Limit(Exception):
    def __init__(self,reason):self.reason=reason


def type_name(value):
    """Use the builtin descriptor, including with hostile metaclass properties."""
    name=type.__dict__['__name__'].__get__(type(value),type)
    return str.__getitem__(name,slice(0,128)).encode('utf-8','replace').decode('utf-8')


class _Capture:
    def __init__(self,limits):
        self.limits=limits;self.remaining=limits.bytes-128;self.nodes=0
        self.seen={};self.held=[]

    def reserve(self,amount):
        if amount>self.remaining:raise _Limit('bytes')
        self.remaining-=amount

    def text(self,value,maximum=None):
        # All callers either check exact str or use a builtin descriptor result.
        prefix=str.__getitem__(value,slice(0,maximum if maximum is not None else self.limits.string))
        prefix=prefix.encode('utf-8','replace').decode('utf-8')
        self.reserve(len(json.dumps(prefix,ensure_ascii=True)))
        return prefix

    def value(self,value,depth=0):
        if self.nodes>=self.limits.nodes:raise _Limit('nodes')
        self.reserve(192);self.nodes+=1
        kind=type(value)
        if value is None:return {'kind':'none','value':None}
        if kind is bool:return {'kind':'bool','value':value}
        if kind is int:
            bits=int.bit_length(value)
            if bits>1500:return {'kind':'int','bits':bits,'truncated':True,'reason':'integer_size'}
            return {'kind':'int','value':self.text(str(value),maximum=512)}
        if kind is float:return {'kind':'float','value':self.text(repr(value))}
        if kind is complex:
            return {'kind':'complex','value':[self.text(repr(value.real)),self.text(repr(value.imag))]}
        if kind is str:
            return {'kind':'str','value':self.text(value),'size':len(value),'truncated':len(value)>self.limits.string}
        if kind is bytes:
            # Hex is unambiguous and cannot contain malformed Unicode.
            prefix=value[:self.limits.string];self.reserve(2*len(prefix)+2)
            return {'kind':'bytes','value':prefix.hex(),'size':len(value),'truncated':len(value)>len(prefix)}
        container=any(kind is candidate for candidate in (list,tuple,dict,set,frozenset))
        if not container:return {'kind':'object','type':self.text(type_name(value),maximum=128)}
        identity=id(value)
        if identity in self.seen:return {'kind':'reference','ref':self.seen[identity]}
        serial=len(self.seen)+1;self.seen[identity]=serial;self.held.append(value)
        size=len(value);node={'kind':type_name(value),'ref':serial,'size':size,'items':[],'truncated':False}
        if kind is set or kind is frozenset:node['unordered']=True
        if not size:return node
        if depth>=self.limits.depth:
            node.update(truncated=True,reason='depth');return node
        try:
            if kind is dict:
                for key,child in itertools.islice(dict.items(value),self.limits.items):
                    self.reserve(4)
                    first=self.value(key,depth+1);second=self.value(child,depth+1)
                    node['items'].append([first,second])
            else:
                for child in itertools.islice(iter(value),self.limits.items):
                    node['items'].append(self.value(child,depth+1))
        except _Limit as exc:
            node.update(truncated=True,reason=exc.reason)
        except RuntimeError:
            # Another recorded thread can mutate an exact builtin dictionary/set.
            node.update(truncated=True,reason='mutated')
        if len(value)!=size or len(node['items'])>size:
            node.update(truncated=True,reason='mutated')
        if len(node['items'])<size and not node['truncated']:
            node.update(truncated=True,reason='items')
        return node


def snapshot(value,limits=None):
    capture=_Capture(limits or ValueLimits())
    try:return capture.value(value)
    except _Limit as exc:return {'kind':'omitted','reason':exc.reason}


def exception_snapshot(exception,limits=None):
    # Read the builtin BaseException slot, bypassing subclass properties and
    # __getattribute__. Arguments can themselves be hostile application objects.
    arguments=BaseException.__dict__['args'].__get__(exception,type(exception))
    return {'type':type_name(exception),'value':snapshot(exception,limits),
            'arguments':snapshot(arguments,limits)}


def snapshot_locals(namespace,limits=None):
    """One shared budget for the entire frame; accepts an exact f_locals dict."""
    if type(namespace) is not dict:raise TypeError('Expected an exact locals dictionary')
    capture=_Capture(limits or ValueLimits());values={};reason=None;scanned=0
    try:
        for name,value in dict.items(namespace):
            scanned+=1
            if scanned>capture.limits.variables*4+64:reason='scan';break
            if type(name) is not str or name.startswith('__'):continue
            if len(values)>=capture.limits.variables:reason='variables';break
            # Never merge long identifiers under a truncated key.
            if len(name)>512:reason='identifier';continue
            key=capture.text(name,maximum=512);capture.reserve(4)
            values[key]=capture.value(value)
    except _Limit as exc:reason=exc.reason
    except RuntimeError:reason='mutated'
    result={'values':values,'truncated':reason is not None,'nodes':capture.nodes}
    if reason:result['reason']=reason
    return result
