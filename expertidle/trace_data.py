"""Bounded recorded-state data and indexes; replay never imports application code."""
from __future__ import annotations

from array import array
from bisect import bisect_right
from dataclasses import dataclass
import hashlib
import json
from pathlib import PurePosixPath
import re
import sys

from expertidle.worker_protocol import ProtocolLimits,ProtocolError,validate_data

MAX_EVENT_BYTES=256*1024
EVENTS=('call','line','return','exception','stdout','stderr')
REASONS=('scan','variables','identifier','bytes','nodes','mutated','depth','items','integer_size')
_JSON_LIMITS=ProtocolLimits(max_frame_bytes=MAX_EVENT_BYTES,max_depth=24,max_nodes=32768,max_string_bytes=16384)
_INTEGER=re.compile(r'-?(?:0|[1-9][0-9]{0,451})\Z')
_FLOAT=re.compile(r'(?:-?inf|nan|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)\Z')


class TraceFormatError(ValueError):pass


def _fail():raise TraceFormatError('Invalid recorded-state data')


def _int(value,low=0,high=2**63-1):
    if type(value) is not int or not low<=value<=high:_fail()


def _str(value,maximum,*,empty=True):
    if type(value) is not str or len(value)>maximum or not empty and not value:_fail()
    try:value.encode('utf-8')
    except UnicodeError:_fail()


def _object(value,required,optional=()):
    if type(value) is not dict or set(value)-set(required)-set(optional) or set(required)-set(value):_fail()


def portable_path(value):
    _str(value,4096,empty=False)
    if '\\' in value or ':' in value or '\0' in value or value.startswith('/'):_fail()
    if any(part in ('','.','..') for part in value.split('/')):_fail()
    if PurePosixPath(value).as_posix()!=value:_fail()
    return value


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise TraceFormatError('Duplicate trace JSON key')
        result[key]=value
    return result


def decode_event(raw):
    if type(raw) is str:
        try:raw=raw.encode('utf-8')
        except UnicodeError:_fail()
    if type(raw) is not bytes or not 1<=len(raw)<=MAX_EVENT_BYTES:_fail()
    try:
        result=json.loads(raw.decode('utf-8'),object_pairs_hook=_pairs,
            parse_constant=lambda value:_fail())
        validate_data(result,_JSON_LIMITS)
    except (ValueError,UnicodeError,RecursionError,ProtocolError):
        raise TraceFormatError('Invalid trace event JSON') from None
    validate_event(result)
    return result


def _values(roots,maximum):
    seen=set();count=0;pending=[(value,0) for value in reversed(roots)]
    while pending:
        node,depth=pending.pop();count+=1
        if count>maximum or depth>5 or type(node) is not dict:_fail()
        kind=node.get('kind')
        if type(kind) is not str:_fail()
        if kind=='none':
            _object(node,('kind','value'))
            if node['value'] is not None:_fail()
        elif kind=='bool':
            _object(node,('kind','value'))
            if type(node['value']) is not bool:_fail()
        elif kind=='int':
            if 'bits' in node:
                _object(node,('kind','bits','truncated','reason'));_int(node['bits'],1501)
                if node['truncated'] is not True or node['reason']!='integer_size':_fail()
            else:
                _object(node,('kind','value'));_str(node['value'],453)
                if _INTEGER.fullmatch(node['value']) is None:_fail()
        elif kind in ('float','complex'):
            _object(node,('kind','value'));values=[node['value']] if kind=='float' else node['value']
            if type(values) is not list or len(values)!=(1 if kind=='float' else 2):_fail()
            for value in values:
                _str(value,32)
                if _FLOAT.fullmatch(value) is None:_fail()
        elif kind in ('str','bytes'):
            _object(node,('kind','value','size','truncated'));_int(node['size'])
            _str(node['value'],2048 if kind=='str' else 4096)
            if type(node['truncated']) is not bool:_fail()
            length=len(node['value'])
            if kind=='bytes':
                if re.fullmatch(r'(?:[0-9a-f]{2})*',node['value']) is None:_fail()
                length//=2
            if length>node['size'] or node['truncated']!=(length<node['size']):_fail()
        elif kind=='object':
            _object(node,('kind','type'));_str(node['type'],128)
        elif kind=='reference':
            _object(node,('kind','ref'));_int(node['ref'],1,2048)
            if node['ref'] not in seen:_fail()
        elif kind=='omitted':
            _object(node,('kind','reason'))
            if node['reason'] not in ('bytes','nodes'):_fail()
        elif kind in ('list','tuple','dict','set','frozenset'):
            required=('kind','ref','size','items','truncated')+(('unordered',) if kind in ('set','frozenset') else ())
            _object(node,required,('reason',));_int(node['ref'],1,2048);_int(node['size'])
            if node['ref'] in seen or type(node['truncated']) is not bool:_fail()
            if 'unordered' in node and node['unordered'] is not True:_fail()
            if 'reason' in node and (node['reason'] not in ('depth','items','bytes','nodes','mutated') or not node['truncated']):_fail()
            if type(node['items']) is not list or len(node['items'])>100:_fail()
            if len(node['items'])>node['size'] and node.get('reason')!='mutated':_fail()
            if len(node['items'])<node['size'] and not node['truncated']:_fail()
            seen.add(node['ref']);children=[]
            if kind=='dict':
                for pair in node['items']:
                    if type(pair) is not list or len(pair)!=2:_fail()
                    children.extend(pair)
            else:children=node['items']
            pending.extend((child,depth+1) for child in reversed(children))
        else:_fail()
    return count


def validate_event(event):
    _object(event,('index','time_ns','thread_id','frame_id','parent','depth','path','line','function','event','locals'),('return','suspended','exception','output'))
    for name in ('index','time_ns','thread_id','line'):_int(event[name])
    _int(event['index'],0,999999);_int(event['line'],0,0xffffffff);_int(event['frame_id'],1,1000000)
    _int(event['depth'],0,511);portable_path(event['path']);_str(event['function'],256)
    parent=event['parent']
    if parent is not None:_int(parent,1,event['frame_id']-1)
    if (parent is None)!=(event['depth']==0):_fail()
    if event['event'] not in EVENTS:_fail()
    local=event['locals'];_object(local,('values','truncated','nodes'),('reason','scope'))
    if type(local['values']) is not dict or len(local['values'])>128 or type(local['truncated']) is not bool:_fail()
    _int(local['nodes'],0,2048)
    for name in local['values']:_str(name,512)
    if 'reason' in local and (local['reason'] not in REASONS[:6] or not local['truncated']):_fail()
    if 'scope' in local and local['scope']!='compiled_locals':_fail()
    if _values(list(local['values'].values()),2048)>local['nodes']:_fail()
    if event['event']=='return':
        if 'return' not in event or type(event.get('suspended')) is not bool:_fail()
        _values([event['return']],2048)
    elif 'return' in event or 'suspended' in event:_fail()
    if event['event']=='exception':
        exception=event.get('exception');_object(exception,('type','value'),('arguments',));_str(exception['type'],128)
        _values([exception['value']],2048)
        if 'arguments' in exception:_values([exception['arguments']],2048)
    elif 'exception' in event:_fail()
    if event['event'] in ('stdout','stderr'):
        if 'output' not in event:_fail()
        _str(event['output'],4096)
    elif 'output' in event:_fail()
    return event


def validate_value(node):
    _values([node],2048)
    return node


@dataclass(slots=True)
class _Frame:
    parent: int | None
    depth: int
    indices: array


class TraceStore:
    """One run, encoded event storage and compact random-access indexes.

    Own this model on a background consumer thread. UI requests return bounded
    detached frames; scanning/import/validation do not belong in paint/data().
    """
    def __init__(self,run_id,sources=None,*,max_events=1000000,max_bytes=64*1024*1024):
        if type(run_id) is not str or not re.fullmatch(r'[0-9a-f]{32}',run_id):raise ValueError('Invalid trace run ID')
        if type(max_events) is not int or not 1<=max_events<=1000000:raise ValueError('Invalid event limit')
        if type(max_bytes) is not int or not 1024*1024<=max_bytes<=128*1024*1024:raise ValueError('Invalid memory limit')
        self.run_id=run_id;self.max_events=max_events;self.max_bytes=max_bytes
        self.sources={};self.source_hashes={};self.cost=256*1024
        self.raw=[];self.frames=[];self.live={};self._active_stack=[];self.paths=[];self.functions=[]
        self._path_ids={};self._function_ids={};self.path_ids=array('H');self.function_ids=array('H')
        self.frame_ids=array('I');self.lines=array('I');self.kinds=bytearray()
        self.thread_id=None;self.last_time=0;self.partial=False;self.reason=None;self.closed=False;self.summary=None
        if sources is not None:
            if type(sources) is not dict or len(sources)>128:raise ValueError('Invalid source snapshots')
            for path,source in sources.items():self.add_source(path,source)

    def __len__(self):return len(self.raw)

    def add_source(self,path,source):
        if self.closed:raise RuntimeError('Trace store is closed')
        portable_path(path);_str(source,2*1024*1024)
        if path not in self.sources and len(self.sources)>=128:raise ValueError('Too many source snapshots')
        encoded=source.encode('utf-8')
        if len(encoded)>2*1024*1024:raise ValueError('Source snapshot exceeds 2 MiB')
        digest=hashlib.sha256(encoded).hexdigest()
        if path in self.sources:
            if self.source_hashes[path]!=digest:raise TraceFormatError('Source snapshot changed within one run')
            return
        cost=sys.getsizeof(source)+sys.getsizeof(path)+256
        if self.cost+cost>self.max_bytes:raise ValueError('Source snapshots exceed trace memory limit')
        self.cost+=cost;self.sources[path]=source;self.source_hashes[path]=digest

    def mark_partial(self,reason):
        if not self.partial:self.partial=True;self.reason=reason

    def append(self,raw):
        if self.closed:raise RuntimeError('Trace store is closed')
        if self.partial and self.reason in ('events','memory','symbols'):return False
        if len(self)>=self.max_events:self.mark_partial('events');return False
        event=decode_event(raw)
        if event['index']!=len(self) or event['time_ns']<self.last_time:raise TraceFormatError('Trace order mismatch')
        if self.thread_id is not None and event['thread_id']!=self.thread_id:raise TraceFormatError('Trace thread scope mismatch')
        frame_id=event['frame_id'];kind=event['event'];parent=event['parent'];depth=event['depth']
        if kind=='call':
            if frame_id!=len(self.frames)+1 or len(self.live)>=512:raise TraceFormatError('Trace frame order mismatch')
            if parent!=(self._active_stack[-1] if self._active_stack else None):raise TraceFormatError('Trace active stack mismatch')
            if parent is not None:
                if parent not in self.live or depth!=self.frames[parent-1].depth+1:raise TraceFormatError('Trace parent mismatch')
        else:
            active=self.live.get(frame_id)
            if active is None or active!=(parent,depth,event['path'],event['function']) or self._active_stack[-1]!=frame_id:raise TraceFormatError('Trace frame mismatch')
        if len(self.paths)+int(event['path'] not in self._path_ids)>512 or len(self.functions)+int(event['function'] not in self._function_ids)>4096:
            self.mark_partial('symbols');return False
        encoded=raw.encode('utf-8') if type(raw) is str else raw
        # Conservative retained-memory ledger includes bytes/list overhead,
        # compact arrays, frame tables and interned path/function strings.
        symbol_cost=sum(sys.getsizeof(event[name])+256 for name,known in (('path',self._path_ids),('function',self._function_ids)) if event[name] not in known)
        cost=len(encoded)+256+(512 if kind=='call' else 0)+symbol_cost
        if self.cost+cost>self.max_bytes:self.mark_partial('memory');return False
        if kind=='call':
            self.frames.append(_Frame(parent,depth,array('I')))
            self.live[frame_id]=(parent,depth,event['path'],event['function'])
            self._active_stack.append(frame_id)
        if event['path'] not in self._path_ids:
            self._path_ids[event['path']]=len(self.paths);self.paths.append(event['path'])
        if event['function'] not in self._function_ids:
            self._function_ids[event['function']]=len(self.functions);self.functions.append(event['function'])
        self.raw.append(encoded);self.frame_ids.append(frame_id);self.lines.append(event['line'])
        self.path_ids.append(self._path_ids[event['path']]);self.function_ids.append(self._function_ids[event['function']])
        self.kinds.append(EVENTS.index(kind));self.frames[frame_id-1].indices.append(event['index'])
        self.thread_id=event['thread_id'];self.last_time=event['time_ns'];self.cost+=cost
        if kind=='return':self.live.pop(frame_id);self._active_stack.pop()
        return True

    def finish(self,summary=None,*,terminal='completed'):
        if self.closed:return
        if terminal!='completed':self.mark_partial(terminal)
        if summary is not None:
            if type(summary) is not dict:raise TraceFormatError('Invalid trace summary')
            count=summary.get('event_count');_int(count,0,1000000)
            if type(summary.get('partial_trace')) is not bool:raise TraceFormatError('Invalid partial trace status')
            if summary['partial_trace']:self.mark_partial(summary.get('reason') or 'partial')
            if count!=len(self) and not self.partial:raise TraceFormatError('Trace event count mismatch')
        if self.live and not self.partial:raise TraceFormatError('Trace ended with active frames')
        self.summary=dict(summary or {});self.closed=True;self.live.clear();self._active_stack.clear()

    def event(self,index):
        if type(index) is not int or not 0<=index<len(self):raise IndexError('Trace event outside recorded range')
        return json.loads(self.raw[index])

    def row(self,index):
        if type(index) is not int or not 0<=index<len(self):raise IndexError('Trace event outside recorded range')
        return {'index':index,'event':EVENTS[self.kinds[index]],'path':self.paths[self.path_ids[index]],
                'line':self.lines[index],'function':self.functions[self.function_ids[index]],'frame_id':self.frame_ids[index]}

    def stack(self,index):
        current=self.event(index);frame_id=current['frame_id'];result=[]
        while frame_id is not None:
            frame=self.frames[frame_id-1];position=bisect_right(frame.indices,index)-1
            if position<0:raise TraceFormatError('Trace frame precedes call')
            result.append(self.event(frame.indices[position]));frame_id=frame.parent
        return result

    def search(self,query,*,start=0,limit=1000):
        _str(query,512)
        if type(start) is not int or not 0<=start<=len(self):raise ValueError('Invalid search start')
        if type(limit) is not int or not 1<=limit<=1000:raise ValueError('Invalid search limit')
        query=query.casefold();paths={i for i,path in enumerate(self.paths) if query in path.casefold()}
        functions={i for i,name in enumerate(self.functions) if query in name.casefold()}
        kinds={i for i,name in enumerate(EVENTS) if query in name};result=[]
        for index in range(start,len(self)):
            if self.path_ids[index] in paths or self.function_ids[index] in functions or self.kinds[index] in kinds:
                result.append(index)
                if len(result)>=limit:break
        return result

    def hotspots(self,path):
        portable_path(path);identity=self._path_ids.get(path);counts={}
        if identity is None:return counts
        for index,path_id in enumerate(self.path_ids):
            if path_id==identity and self.kinds[index]==EVENTS.index('line'):
                line=self.lines[index];counts[line]=counts.get(line,0)+1
        return counts

    def clear(self):
        self.raw.clear();self.frames.clear();self.live.clear();self._active_stack.clear();self.paths.clear();self.functions.clear()
        self._path_ids.clear();self._function_ids.clear();self.sources.clear();self.source_hashes.clear()
        self.path_ids=array('H');self.function_ids=array('H');self.frame_ids=array('I');self.lines=array('I');self.kinds=bytearray()
        self.closed=True;self.cost=0;self.summary=None
