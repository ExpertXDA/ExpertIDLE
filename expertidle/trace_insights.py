"""Bounded projection of already recorded states into editor line badges.

This module never evaluates source expressions.  It only names interesting
source lines with ``ast`` and reads values already captured by TraceStore.
"""
from __future__ import annotations

import ast
import json

from .trace_data import EVENTS


MAX_BADGES=250
MAX_VISIBLE=50
MAX_RESULT_BYTES=1024*1024


def _targets(node):
    result=[]
    def visit(value):
        if isinstance(value,ast.Name):result.append(value.id)
        elif isinstance(value,(ast.Tuple,ast.List)):
            for item in value.elts:visit(item)
        elif isinstance(value,(ast.Attribute,ast.Subscript)):
            while isinstance(value,(ast.Attribute,ast.Subscript)):value=value.value
            if isinstance(value,ast.Name):result.append(value.id)
    if isinstance(node,(ast.Assign,ast.AnnAssign,ast.AugAssign)):
        values=node.targets if isinstance(node,ast.Assign) else [node.target]
        for value in values:visit(value)
    elif isinstance(node,(ast.For,ast.AsyncFor,ast.comprehension)):visit(node.target)
    elif isinstance(node,ast.NamedExpr):visit(node.target)
    return tuple(dict.fromkeys(result))


def _names(node):
    return tuple(dict.fromkeys(child.id for child in ast.walk(node)
                               if isinstance(child,ast.Name) and isinstance(child.ctx,ast.Load)))


def classify(source):
    """Return line -> (kind, names) without retaining an AST."""
    try:tree=ast.parse(source)
    except (SyntaxError,ValueError,MemoryError,RecursionError):return {}
    result={}
    for node in ast.walk(tree):
        names=()
        if isinstance(node,(ast.Assign,ast.AnnAssign,ast.AugAssign,ast.For,ast.AsyncFor)):
            names=_targets(node);kind='assignment'
        elif isinstance(node,ast.Return):kind='return'
        elif isinstance(node,(ast.If,ast.While,ast.Assert)):
            names=_names(node.test);kind='check'
        else:continue
        line=getattr(node,'lineno',0)
        if line and line not in result:result[line]=(kind,names[:8])
    return result


def _references(values):
    refs={};pending=list(values.values())
    while pending:
        node=pending.pop()
        if type(node) is not dict:continue
        if node.get('kind') in ('list','tuple','dict','set','frozenset'):
            refs[node['ref']]=node
            for item in node.get('items',()):
                pending.extend(item if node['kind']=='dict' else (item,))
    return refs


def _resolve(node,refs):
    seen=set()
    while type(node) is dict and node.get('kind')=='reference' and node.get('ref') not in seen:
        seen.add(node['ref']);node=refs.get(node['ref'],node)
    return node


def preview(node,refs=None):
    refs=refs or {};node=_resolve(node,refs);kind=node.get('kind','object')
    if kind=='str':
        value=node.get('value','');return repr(value[:72])+('…' if node.get('truncated') or len(value)>72 else ''),'str'
    if kind=='bytes':return "b'"+node.get('value','')[:48]+("…'" if node.get('truncated') else "'"),'bytes'
    if kind=='int':return node.get('value',str(node.get('bits','?'))+' bits'),'int'
    if kind=='float':return node.get('value','?'),'float'
    if kind=='complex':return '('+', '.join(node.get('value',()))+')','complex'
    if kind=='none':return 'None','NoneType'
    if kind=='bool':return ('True' if node.get('value') else 'False'),'bool'
    if kind=='object':return '<снимок недоступен>',node.get('type','object')
    if kind=='omitted':return '… '+node.get('reason','limit'),'ограничено'
    if kind=='reference':return '↩ значение вне фрагмента','reference'
    return str(node.get('size',0))+' эл.'+(' · частично' if node.get('truncated') else ''),kind


def _values(event,names):
    values=event['locals']['values'];refs=_references(values);result=[]
    for name in names:
        node=values.get(name)
        if node is not None:
            text,kind=preview(node,refs);result.append({'name':name,'value':text,'type':kind})
    return result


def project(store,path,*,limit=MAX_BADGES,max_bytes=MAX_RESULT_BYTES):
    """Project a TraceStore on its owner thread into detached bounded rows."""
    if type(limit) is not int or not 1<=limit<=MAX_BADGES:raise ValueError('Invalid insights limit')
    source=store.sources.get(path)
    if source is None:return {'badges':[],'omitted':0,'source_missing':True}
    classes=classify(source);candidates={};visits={};errors={}
    identity=store._path_ids.get(path)
    if identity is None:return {'badges':[],'omitted':0,'source_missing':False}
    line_kind=EVENTS.index('line');exception_kind=EVENTS.index('exception');return_kind=EVENTS.index('return')
    # A line event contains state before the line.  The next event in the same
    # frame is the first recorded state after it, even when child calls occurred.
    for frame in store.frames:
        indices=frame.indices
        for position,index in enumerate(indices):
            if store.path_ids[index]!=identity:continue
            line=store.lines[index];kind=store.kinds[index]
            if kind==line_kind and line in classes:
                visits[line]=visits.get(line,0)+1
                after=indices[position+1] if position+1<len(indices) else index
                candidates[line]=(index,after)
            elif kind==exception_kind:errors[line]=index
            elif kind==return_kind and line in classes and classes[line][0]=='return' and line not in candidates:
                candidates[line]=(index,index);visits[line]=1
    selected=sorted(set(candidates)|set(errors))
    omitted=max(0,len(selected)-limit);selected=selected[-limit:]
    badges=[];used=128
    for line in selected:
        if line in errors:
            event=store.event(errors[line]);error=event.get('exception',{})
            badge={'line':line,'kind':'error','text':error.get('type','Ошибка'),'type':'error',
                   'count':1,'event_index':errors[line]}
        else:
            before,after=candidates[line];source_kind,names=classes[line]
            chosen=before if source_kind=='check' else after;event=store.event(chosen)
            if source_kind=='return' and event.get('event')=='return':
                value,kind=preview(event['return'],_references(event['locals']['values']))
                entries=[{'name':'return','value':value,'type':kind}]
            else:entries=_values(event,names)
            if not entries:continue
            text=' · '.join(item['name']+' = '+item['value']+' : '+item['type'] for item in entries[:3])
            badge={'line':line,'kind':source_kind,'text':text,'type':entries[0]['type'],
                   'count':visits.get(line,1),'event_index':chosen,'values':entries}
        encoded=len(json.dumps(badge,ensure_ascii=False,separators=(',',':')).encode('utf-8'))+96
        if used+encoded>max_bytes:
            omitted+=len(selected)-len(badges);break
        used+=encoded;badges.append(badge)
    return {'badges':badges,'omitted':omitted,'source_missing':False,'bytes':used}
