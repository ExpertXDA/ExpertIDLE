"""Deterministic static actions in a worker, with local edits and diff previews."""
from __future__ import annotations

import ast
from bisect import bisect_right
import builtins
import difflib
import hashlib
import io
import json
import keyword
import re
import tokenize
import unicodedata

from .code_edits import source_hash,apply_edits,diagnostics_context,MAX_EDITS,MAX_STATIC_SOURCE,EXPLANATIONS
from .python_scopes import Positions,Scopes

MAX_SOURCE=MAX_STATIC_SOURCE
MAX_ACTIONS=16
IMPORTS={'Path':[('pathlib','Path')],'PurePath':[('pathlib','PurePath')],
    'Counter':[('collections','Counter')],'defaultdict':[('collections','defaultdict')],'deque':[('collections','deque')],
    'dataclass':[('dataclasses','dataclass')],'field':[('dataclasses','field')],
    'sqrt':[('math','sqrt'),('cmath','sqrt')],'sleep':[('time','sleep'),('asyncio','sleep')],
    'datetime':[('datetime','datetime')],'timedelta':[('datetime','timedelta')],
    'mean':[('statistics','mean')],'median':[('statistics','median')]}
MODULES=('json','os','sys','re','math','cmath','time','random','pathlib','collections','asyncio','itertools','functools','statistics')
EXPORTS={'math':('sqrt','sin','cos','tan','pi','ceil','floor','log','exp','factorial'),
         'collections':('Counter','defaultdict','deque'),'pathlib':('Path','PurePath'),
         'datetime':('datetime','date','timedelta','timezone')}
TYPOS={'pritn':'print','prnit':'print','pirnt':'print','rnage':'range','raange':'range','isintance':'isinstance'}
DYNAMIC_NAMES=frozenset(('exec','eval','globals','locals','vars','getattr','setattr','delattr','__import__','__builtins__'))
DYNAMIC_ATTRIBUTES=DYNAMIC_NAMES|{'import_module','exec_module','f_locals','f_globals','_getframe','currentframe','__getattribute__','__dict__'}


def _one_typo(left,right):
    if len(left)<4 or abs(len(left)-len(right))>1:return False
    if len(left)==len(right):
        different=[i for i,(a,b) in enumerate(zip(left,right)) if a!=b]
        return len(different)==1 or (len(different)==2 and different[1]==different[0]+1
            and left[different[0]]==right[different[1]] and left[different[1]]==right[different[0]])
    short,long=(left,right) if len(left)<len(right) else (right,left)
    index=next((i for i,(a,b) in enumerate(zip(short,long)) if a!=b),len(short))
    return short[index:]==long[index+1:]


def guard(tree):
    imports={id(node) for node in tree.body if isinstance(node,(ast.Import,ast.ImportFrom))}
    for node in ast.walk(tree):
        if isinstance(node,ast.Name) and node.id=='__all__':return 'Есть __all__: нельзя безопасно менять экспортируемые имена.'
        # A loaded builtin can be assigned/passed before the eventual call.
        # Checking only Call.func misses evaluate=eval; evaluate("local_name").
        if isinstance(node,ast.Name) and node.id in DYNAMIC_NAMES:
            return 'Есть динамический доступ к именам: нельзя безопасно исправить их автоматически.'
        if isinstance(node,ast.Attribute) and node.attr in DYNAMIC_ATTRIBUTES:
            return 'Есть динамический доступ к именам или загрузка модулей: статических сведений недостаточно.'
        if getattr(node,'decorator_list',[]):return 'Есть декораторы: недостаточно статических сведений для безопасной правки имён.'
        if getattr(node,'type_params',[]):return 'Параметры обобщённых типов требуют отдельного анализа области видимости.'
        if isinstance(node,(ast.Import,ast.ImportFrom)):
            if id(node) not in imports:return 'Есть вложенные/условные импорты: автоматическая правка имён недоступна.'
            if any(alias.asname or alias.name=='*' for alias in node.names):return 'Есть import alias или import *: нельзя безопасно исправить имена автоматически.'
            if (isinstance(node,ast.ImportFrom) and (node.module or '').split('.')[0]=='importlib') or any(alias.name.split('.')[0]=='importlib' for alias in node.names):
                return 'Есть importlib: имена могут определяться динамически.'
    return ''


def _parse(source):
    tree=ast.parse(source);compile(tree,'<static-code-action>','exec');return tree


def _diff(before,after):
    pieces=[];size=0;limited=False
    for part in difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='До правки',tofile='После правки',n=3):
        if size+len(part)>16000:
            pieces.append(part[:16000-size]);limited=True;break
        pieces.append(part);size+=len(part)
    return ''.join(pieces),limited


def proposal(source,edits,title,kind,context,*,confidence=.95,diagnostic=None):
    after=apply_edits(source,edits)
    if after==source:return None
    _parse(after)
    digest=source_hash(source);identity=[digest,context.get('document_id'),context.get('revision',0),kind,edits]
    diff,limited=_diff(source,after)
    return {'id':hashlib.sha256(json.dumps(identity,ensure_ascii=True,sort_keys=True).encode()).hexdigest()[:24],
        'title':title,'kind':kind,'confidence':confidence,'document_id':context.get('document_id'),
        'revision':context.get('revision',0),'source_hash':digest,'diagnostic_id':diagnostic,
        'edits':edits,'diff':diff,'diff_limited':limited}


def _string_mentions(tree,name):
    return any(isinstance(node,ast.Constant) and type(node.value) is str and re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',node.value)
               for node in ast.walk(tree))


def _remove_import(source,node,alias,positions):
    a,b=positions.bounds(node)
    if any(t.type==tokenize.COMMENT and a<=positions.point(*t.start)<b for t in positions.tokens):return None
    index=node.names.index(alias)
    if len(node.names)>1:
        if index<len(node.names)-1:start=positions.bounds(alias)[0];end=positions.bounds(node.names[index+1])[0]
        else:start=positions.bounds(node.names[index-1])[1];end=positions.bounds(alias)[1]
        return [{'start':start,'end':end,'text':''}]
    line_start=positions.starts[node.lineno-1];line_end=positions.starts[node.end_lineno]
    prefix=source[line_start:a];suffix=source[b:line_end]
    if not prefix.strip():
        if suffix.lstrip().startswith(';'):
            separator=b+len(suffix)-len(suffix.lstrip());end=separator+1
            while end<len(source) and source[end] in ' \t':end+=1
            return [{'start':a,'end':end,'text':''}]
        if suffix.strip().startswith('#'):
            end=b
            while end<line_end and source[end] in ' \t':end+=1
            return [{'start':a,'end':end,'text':''}]
        return [{'start':line_start,'end':line_end,'text':''}]
    if prefix.rstrip().endswith(';'):
        start=line_start+len(prefix.rstrip())-1
        return [{'start':start,'end':b,'text':''}]
    return None


def _import_edit(source,tree,positions,module,name):
    header=[]
    for index,node in enumerate(tree.body):
        doc=index==0 and isinstance(node,ast.Expr) and isinstance(node.value,ast.Constant) and type(node.value.value) is str
        if doc or isinstance(node,(ast.Import,ast.ImportFrom)):header.append(node)
        else:break
    newline='\r\n' if '\r\n' in source else '\n'
    if header:
        last=header[-1]
        # Inserting after a header line must not leave uses on that same line
        # before the new import, or move a module docstring away from first.
        if any(n.lineno<=last.end_lineno and n not in header for n in tree.body):return None
        position=positions.starts[last.end_lineno]
    else:position=positions.starts[tree.body[0].lineno-1] if tree.body else len(source)
    prefix=newline if position and source[position-1]!='\n' else ''
    text=('from '+module+' import '+name) if name else ('import '+module)
    return [{'start':position,'end':position,'text':prefix+text+newline}]


def _whitespace(source,positions,line,width,tree=None,error=None):
    if not 1<=line<=len(positions.lines):return []
    text=positions.lines[line-1];plain=text.rstrip('\r\n');start=positions.starts[line-1]
    strings=[(positions.point(*t.start),positions.point(*t.end)) for t in positions.tokens
        if t.type==tokenize.STRING or tokenize.tok_name.get(t.type,'').endswith('STRING_MIDDLE')]
    candidates=[];trailing=re.search(r'[ \t]+$',plain)
    if trailing:candidates.append(('Убрать пробелы в конце этой строки',[{'start':start+trailing.start(),'end':start+trailing.end(),'text':''}]))
    leading=re.match(r'[ \t]*',plain)[0]
    if '\t' in leading:
        for columns in sorted({width,8}):candidates.append((f'Заменить табы отступа на пробелы ({columns} колонок)',[{'start':start,'end':start+len(leading),'text':leading.expandtabs(columns)}]))
    if isinstance(error,IndentationError):
        previous=next((value.rstrip('\r\n') for value in reversed(positions.lines[:line-1]) if value.strip() and not value.lstrip().startswith('#')),'')
        base=re.match(r'[ \t]*',previous)[0]
        desired=base+' '*width if previous.rstrip().endswith(':') else base
        if desired!=leading:candidates.append(('Исправить отступ только этой строки',[{'start':start,'end':start+len(leading),'text':desired}]))
    result=[];seen=set()
    for title,edits in candidates:
        if any((a<edit['start']<b if edit['start']==edit['end'] else edit['start']<b and edit['end']>a)
               for edit in edits for a,b in strings):continue
        after=apply_edits(source,edits)
        try:parsed=_parse(after)
        except (SyntaxError,ValueError):continue
        if tree is not None and ast.dump(tree)!=ast.dump(parsed):continue
        if tree is None and guard(parsed):continue
        if after in seen:continue
        seen.add(after);result.append((title,edits))
    return result


def _local_rename(source,tree,graph,reference,new_name):
    if type(new_name) is not str or not 1<=len(new_name)<=128 or not new_name.isidentifier() or keyword.iskeyword(new_name):raise ValueError('Новое имя должно быть допустимым Python-идентификатором.')
    if unicodedata.normalize('NFKC',new_name)!=new_name:raise ValueError('Имя с неоднозначной Unicode-нормализацией не применяется.')
    if reference is None:raise ValueError('Поставь каретку на локальную переменную.')
    owner=graph.resolve(reference.scope,reference.name)
    if owner is None or owner.kind not in ('function','comprehension') or owner.bindings.get(reference.name)!={'local'}:
        raise ValueError('Доступны локальные переменные функции/генератора. Параметры, функции, импорты и внешний API не переименовываются этой командой.')
    if new_name==reference.name:raise ValueError('Имя не изменилось.')
    if new_name in owner.bindings:raise ValueError('Новое имя уже определено в этой области видимости.')
    related=graph.related(reference)
    if len(related)>MAX_EDITS:raise ValueError('Слишком много вхождений для одной безопасной правки.')
    edits=[{'start':r.start,'end':r.end,'text':new_name} for r in related]
    after=apply_edits(source,edits);parsed=_parse(after);updated=Scopes(after,parsed)
    if len(updated.references)!=len(graph.references) or len(updated.scopes)!=len(graph.scopes):raise ValueError('Структура исходника изменилась неожиданным образом.')
    targets={id(r) for r in related}
    for old,new in zip(graph.references,updated.references):
        expected=new_name if id(old) in targets else old.name
        previous=graph.resolve(old.scope,old.name);current=updated.resolve(new.scope,new.name)
        if new.name!=expected or (previous.index if previous else None)!=(current.index if current else None):
            raise ValueError('Новое имя затеняет существующее имя или меняет область видимости.')
    return edits


def actions(payload,context,*,rename=False,usages=False):
    source=payload.get('source','')
    if type(source) is not str or len(source)>MAX_SOURCE:return {'actions':[],'message':'Статические действия ограничены 400000 символами. Исходник не изменён.','limited':True}
    line=payload.get('line',1);column=payload.get('column',0);width=payload.get('indent_width',4)
    if type(line) is not int or type(column) is not int or line<1 or column<0 or type(width) is not int or not 1<=width<=8:raise ValueError('Некорректная позиция или ширина отступа.')
    positions=Positions(source);error=None;tree=None
    try:tree=_parse(source)
    except (SyntaxError,ValueError) as exc:error=exc
    graph=Scopes(source,tree,positions) if tree is not None else None
    from .analysis_worker import diagnose
    diagnostics=diagnostics_context(diagnose(source,tree=tree,graph=graph,focus_line=line),source,context.get('document_id'),context.get('revision',0))
    selected=[d for d in diagnostics if d['line']==line];reason=guard(tree) if tree is not None else 'Сначала исправь синтаксическую ошибку.'
    proposals=[]
    def add(edits,title,kind,confidence=.95,diagnostic=None):
        if edits is None or len(proposals)>=MAX_ACTIONS:return
        try:value=proposal(source,edits,title,kind,context,confidence=confidence,diagnostic=diagnostic)
        except (SyntaxError,ValueError):return
        if value and not any(a['edits']==value['edits'] for a in proposals):proposals.append(value)
    if tree is None:
        if isinstance(error,IndentationError):line=error.lineno or line
        for title,edits in _whitespace(source,positions,line,width,error=error):add(edits,title,'indentation',.9)
        return {'actions':proposals,'diagnostics':diagnostics,'message':reason,'rename_available':False}
    reference=graph.at(line,column)
    if usages:
        matches=graph.related(reference) if reference else []
        return {'items':[{'start':r.start,'end':r.end,'line':bisect_right(positions.starts,r.start),
                         'column':r.start-positions.starts[bisect_right(positions.starts,r.start)-1]} for r in matches[:2000]],
                'limited':len(matches)>2000,'message':'Статические вхождения в текущем файле; без исполнения и межфайловых предположений.'}
    if rename:
        if reason:raise ValueError(reason)
        edits=_local_rename(source,tree,graph,reference,payload.get('new_name'))
        value=proposal(source,edits,f'Переименовать {reference.name} → {payload["new_name"]}','rename',context)
        return {'actions':[value] if value else [],'diagnostics':diagnostics}
    for title,edits in _whitespace(source,positions,line,width,tree=tree):add(edits,title,'whitespace',.99)
    rename_available=not reason and reference is not None and (owner:=graph.resolve(reference.scope,reference.name)) is not None and owner.kind in ('function','comprehension') and owner.bindings.get(reference.name)=={'local'}
    if not reason:
        referenced={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        for diagnostic in selected:
            symbol=diagnostic.get('symbol');identity=diagnostic['diagnostic_id']
            if diagnostic['code']=='H101' and symbol and not _string_mentions(tree,symbol):
                for node in tree.body:
                    if isinstance(node,(ast.Import,ast.ImportFrom)) and getattr(node,'module',None)!='__future__':
                        for alias in node.names:
                            if (alias.name.split('.')[0])==symbol and symbol not in referenced:
                                add(_remove_import(source,node,alias,positions),'Убрать неиспользуемый импорт '+symbol,'unused-import',diagnostic=identity)
            if diagnostic['code']=='W101' and symbol:
                for module,name in IMPORTS.get(symbol,[]):
                    add(_import_edit(source,tree,positions,module,name),f'Добавить from {module} import {name}','add-import',.9,identity)
                if symbol in MODULES:add(_import_edit(source,tree,positions,symbol,None),'Добавить import '+symbol,'add-import',.95,identity)
                target=next((r for r in graph.references if r.name==symbol and r.start==positions.point(diagnostic['line'],diagnostic['column'])),None)
                candidates=[]
                if symbol in TYPOS:candidates.append(TYPOS[symbol])
                if target:
                    available=set(dir(builtins))
                    scope=target.scope
                    while scope is not None:
                        available.update(scope.bindings);scope=scope.parent
                    nearest=[name for name in sorted(available) if _one_typo(symbol,name)]
                    if len(nearest)==1:candidates.extend(nearest)
                    for name in dict.fromkeys(candidates):
                        if name==symbol:continue
                        owner=graph.resolve(target.scope,name)
                        if owner is None and name not in dir(builtins):continue
                        if owner is target.scope and not any(r.name==name and r.scope is owner and r.kind not in ('load','declaration') and r.start<target.start for r in graph.references):continue
                        add([{'start':target.start,'end':target.end,'text':name}],f'Исправить опечатку {symbol} → {name}','typo',.96,identity)
        # A misspelled member in a known import is a name correction, not a
        # package lookup. Reject shadowing and update only AST name references.
        for node in tree.body:
            if not isinstance(node,ast.ImportFrom) or node.module not in EXPORTS or not node.lineno<=line<=node.end_lineno:continue
            for alias in node.names:
                if alias.name in EXPORTS[node.module]:continue
                matches=difflib.get_close_matches(alias.name,EXPORTS[node.module],n=2,cutoff=.82)
                if len(matches)!=1:continue
                new=matches[0]
                if any(r.name in (alias.name,new) and r.kind not in ('load','import') for r in graph.references) or _string_mentions(tree,alias.name):continue
                old=next((r for r in graph.references if r.kind=='import' and r.name==alias.name and positions.bounds(alias)[0]<=r.start<positions.bounds(alias)[1]),None)
                if old is None:continue
                related=graph.related(old)
                if len(related)>MAX_EDITS or new in graph.module.bindings:continue
                edits=[{'start':r.start,'end':r.end,'text':new} for r in related]
                add(edits,f'Исправить from {node.module} import {alias.name} → {new}','correct-import',.94)
    proposals.sort(key=lambda p:(-p['confidence'],p['title']))
    return {'actions':proposals,'diagnostics':diagnostics,'message':reason or ('Нет безопасных автоматических исправлений для этой позиции.' if not proposals else ''),
            'rename_available':rename_available,'symbol':reference.name if reference else None,
            'explanations':[{'diagnostic_id':d['diagnostic_id'],'code':d['code'],'message':EXPLANATIONS.get(d['code'],'Нет локального описания для этого кода.')} for d in selected]}


def dispatch(message):
    try:return actions(message['payload'],message,rename=message['kind']=='code.rename',usages=message['kind']=='code.usages')
    except (ValueError,RecursionError) as exc:return {'actions':[],'message':str(exc)[:1000],'rename_available':False}
