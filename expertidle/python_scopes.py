"""Static lexical bindings for local rename/occurrences. Never imports source."""
from __future__ import annotations

import ast
from bisect import bisect_left
from dataclasses import dataclass,field
import io
import tokenize
import unicodedata


class Positions:
    def __init__(self,source,*,collect_tokens=True):
        self.source=source;parts=source.split('\n');self.lines=[line+'\n' for line in parts[:-1]]+[parts[-1]];self.starts=[];offset=0
        for line in self.lines:self.starts.append(offset);offset+=len(line)
        self.starts.append(offset)
        self.tokens=[];self.names={};self.collect_tokens=collect_tokens
        if not collect_tokens:return
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if len(self.tokens)>=100000:raise ValueError('Лимит токенов статического анализа (100000).')
                self.tokens.append(token)
                if token.type==tokenize.NAME:
                    key=unicodedata.normalize('NFKC',token.string)
                    self.names.setdefault(key,[]).append((self.point(*token.start),self.point(*token.end)))
        except (tokenize.TokenError,IndentationError,SyntaxError):pass
    def point(self,line,column,*,utf8=False):
        if not 1<=line<=len(self.lines):return len(self.source)
        text=self.lines[line-1]
        if utf8:column=len(text.encode('utf-8')[:column].decode('utf-8','ignore'))
        return self.starts[line-1]+min(column,len(text))
    def bounds(self,node):
        return self.point(node.lineno,node.col_offset,utf8=True),self.point(node.end_lineno,node.end_col_offset,utf8=True)
    def name(self,node,name,*,last=False,header=False):
        a,b=self.bounds(node)
        if not self.collect_tokens:return a,a
        if header and getattr(node,'body',None):b=self.bounds(node.body[0])[0]
        values=self.names.get(name,[]);index=bisect_left(values,(a,-1));found=[]
        while index<len(values) and values[index][0]<b:found.append(values[index]);index+=1
        if not found:raise ValueError('Не удалось однозначно найти имя в исходнике.')
        return found[-1] if last else found[0]


@dataclass(eq=False)
class Scope:
    index:int
    kind:str
    parent:Scope|None
    node:ast.AST
    bindings:dict=field(default_factory=dict)
    globals:set=field(default_factory=set)
    nonlocals:set=field(default_factory=set)


@dataclass
class Reference:
    name:str
    scope:Scope
    start:int
    end:int
    kind:str


class Scopes(ast.NodeVisitor):
    def __init__(self,source,tree,positions=None):
        self.positions=positions or Positions(source);self.scopes=[];self.references=[]
        self.current=self.new_scope('module',None,tree);self.module=self.current;self.visit(tree)
    def new_scope(self,kind,parent,node):
        scope=Scope(len(self.scopes),kind,parent,node);self.scopes.append(scope);return scope
    def reference(self,name,node,kind='load',*,scope=None,last=False,header=False,bounds=None):
        scope=scope or self.current
        a,b=bounds if bounds is not None else self.positions.name(node,name,last=last,header=header)
        ref=Reference(name,scope,a,b,kind);self.references.append(ref)
        if kind not in ('load','declaration'):scope.bindings.setdefault(name,set()).add(kind)
        return ref
    def visit_Name(self,node):
        kind='load' if isinstance(node.ctx,ast.Load) else 'local'
        self.reference(node.id,node,kind,bounds=self.positions.bounds(node))
    def function(self,node,kind='function'):
        outer=self.current
        if kind!='lambda':self.reference(node.name,node,'definition')
        for decorator in getattr(node,'decorator_list',[]):self.visit(decorator)
        arguments=node.args
        for value in [*arguments.defaults,*arguments.kw_defaults]:
            if value is not None:self.visit(value)
        args=[*arguments.posonlyargs,*arguments.args,*arguments.kwonlyargs]
        if arguments.vararg:args.append(arguments.vararg)
        if arguments.kwarg:args.append(arguments.kwarg)
        for argument in args:
            if argument.annotation:self.visit(argument.annotation)
        if getattr(node,'returns',None):self.visit(node.returns)
        self.current=self.new_scope(kind,outer,node)
        for argument in args:self.reference(argument.arg,argument,'parameter')
        if kind=='lambda':self.visit(node.body)
        else:
            for statement in node.body:self.visit(statement)
        self.current=outer
    def visit_FunctionDef(self,node):self.function(node)
    def visit_AsyncFunctionDef(self,node):self.function(node)
    def visit_Lambda(self,node):self.function(node,'lambda')
    def visit_ClassDef(self,node):
        self.reference(node.name,node,'definition');outer=self.current
        for value in [*node.decorator_list,*node.bases,*[k.value for k in node.keywords]]:self.visit(value)
        self.current=self.new_scope('class',outer,node)
        for statement in node.body:self.visit(statement)
        self.current=outer
    def comprehension(self,node):
        outer=self.current;first=node.generators[0];self.visit(first.iter)
        self.current=self.new_scope('comprehension',outer,node)
        for index,generator in enumerate(node.generators):
            if index:self.visit(generator.iter)
            self.visit(generator.target)
            for condition in generator.ifs:self.visit(condition)
        if isinstance(node,ast.DictComp):self.visit(node.key);self.visit(node.value)
        else:self.visit(node.elt)
        self.current=outer
    visit_ListComp=visit_SetComp=visit_GeneratorExp=visit_DictComp=comprehension
    def visit_NamedExpr(self,node):
        self.visit(node.value);outer=self.current
        while self.current.kind=='comprehension':self.current=self.current.parent
        self.visit(node.target);self.current=outer
    def visit_Global(self,node):
        self.current.globals.update(node.names)
        for name in node.names:self.reference(name,node,'declaration')
    def visit_Nonlocal(self,node):
        self.current.nonlocals.update(node.names)
        for name in node.names:self.reference(name,node,'declaration')
    def visit_Import(self,node):
        for alias in node.names:self.reference(alias.asname or alias.name.split('.')[0],alias,'import',last=bool(alias.asname))
    def visit_ImportFrom(self,node):
        for alias in node.names:
            if alias.name!='*':self.reference(alias.asname or alias.name,alias,'import',last=bool(alias.asname))
    def visit_ExceptHandler(self,node):
        if node.type:self.visit(node.type)
        if node.name:self.reference(node.name,node,'local',last=True,header=True)
        for statement in node.body:self.visit(statement)
    def visit_MatchAs(self,node):
        if node.pattern:self.visit(node.pattern)
        if node.name:self.reference(node.name,node,'local',last=True)
    def visit_MatchStar(self,node):
        if node.name:self.reference(node.name,node,'local',last=True)
    def visit_MatchMapping(self,node):
        for key in node.keys:self.visit(key)
        for pattern in node.patterns:self.visit(pattern)
        if node.rest:self.reference(node.rest,node,'local',last=True)
    def resolve(self,scope,name):
        if name in scope.globals:return self.module if name in self.module.bindings else None
        if name in scope.nonlocals:
            parent=scope.parent
            while parent is not None:
                if parent.kind in ('function','lambda') and name in parent.bindings and name not in parent.globals:return parent
                parent=parent.parent
            return None
        if name in scope.bindings:return scope
        parent=scope.parent
        while parent is not None:
            if parent.kind!='class':return self.resolve(parent,name)
            parent=parent.parent
        return None
    def at(self,line,column):
        position=self.positions.point(line,column)
        values=[r for r in self.references if r.start<=position<r.end]
        if not values:values=[r for r in self.references if r.start<position<=r.end]
        return min(values,key=lambda r:r.end-r.start) if values else None
    def related(self,reference):
        owner=self.resolve(reference.scope,reference.name)
        return [r for r in self.references if r.name==reference.name and self.resolve(r.scope,r.name) is owner]
