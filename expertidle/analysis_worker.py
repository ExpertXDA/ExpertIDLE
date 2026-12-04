"""Isolated static analysis. Never imports or executes the edited source."""
from __future__ import annotations
import ast
import builtins
import json
from pathlib import Path
import symtable
import sys
import traceback


def diagnose(source: str, filename='untitled.py', *, tree=None, graph=None, focus_line=None):
    result = []
    try:
        if tree is None:tree = ast.parse(source, filename=filename)
        compile(tree, filename, 'exec')
    except (SyntaxError, ValueError) as exc:
        return [{'line':max(1,getattr(exc,'lineno',1) or 1), 'column':max(0,(getattr(exc,'offset',1) or 1)-1),
                 'end_column':max(1,(getattr(exc,'end_offset',2) or 2)-1), 'severity':'error','code':'E001','message':getattr(exc,'msg',str(exc))}]
    # Conservative module-global checks. Conditional definitions and dynamic
    # imports cannot be fully known statically; these findings are warnings.
    table = symtable.symtable(source, filename, 'exec')
    lines=source.split('\n')
    known = set(dir(builtins)) | {'__name__','__file__','__package__','__doc__','__spec__','__loader__','__builtins__','__cached__','__annotations__'}
    known |= {symbol.get_name() for symbol in table.get_symbols() if symbol.is_assigned() or symbol.is_imported() or symbol.is_parameter()}
    dynamic = any(isinstance(n,ast.ImportFrom) and any(a.name=='*' for a in n.names) for n in ast.walk(tree))
    unresolved = set()
    def visit(scope):
        for symbol in scope.get_symbols():
            if symbol.is_referenced() and symbol.is_global() and symbol.get_name() not in known:
                unresolved.add(symbol.get_name())
        for child in scope.get_children(): visit(child)
    visit(table)
    if not dynamic:
        unresolved_positions=None
        if unresolved and not any(getattr(node,'type_params',[]) for node in ast.walk(tree)):
            if graph is None:
                try:
                    from .python_scopes import Scopes,Positions
                except ImportError:
                    from python_scopes import Scopes,Positions
                graph=Scopes(source,tree,Positions(source,collect_tokens=False))
            unresolved_positions={r.start for r in graph.references if r.kind=='load' and r.name in unresolved and graph.resolve(r.scope,r.name) is None}
        seen = set()
        for node in ast.walk(tree):
            if isinstance(node,ast.Name) and isinstance(node.ctx,ast.Load) and node.id in unresolved and node.id not in seen and (focus_line is None or node.lineno==focus_line):
                # ast columns are UTF-8 byte offsets; normalize to Python characters.
                line=lines[node.lineno-1]
                column=len(line.encode('utf-8')[:node.col_offset].decode('utf-8','ignore'))
                if unresolved_positions is not None and graph.positions.point(node.lineno,column) not in unresolved_positions:continue
                seen.add(node.id)
                end=len(line.encode('utf-8')[:node.end_col_offset].decode('utf-8','ignore'))
                result.append({'line':node.lineno,'column':column,'end_column':end,'symbol':node.id,'severity':'warning','code':'W101','message':f'Имя «{node.id}» не найдено статическим анализом. Проверь определение / импорт.'})
                if len(result)>=200:return result
    referenced = {n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
    exported = any(isinstance(n,ast.Name) and n.id=='__all__' for n in ast.walk(tree))
    if not exported:
        for node in tree.body:
            if isinstance(node,(ast.Import,ast.ImportFrom)):
                if isinstance(node,ast.ImportFrom) and node.module=='__future__': continue
                for item in node.names:
                    if focus_line is not None and item.lineno!=focus_line:continue
                    name=item.asname or item.name.split('.')[0]
                    if name!='*' and name not in referenced:
                        line=lines[item.lineno-1]
                        column=len(line.encode('utf-8')[:item.col_offset].decode('utf-8','ignore'))
                        end=len(line.encode('utf-8')[:item.end_col_offset].decode('utf-8','ignore')) if item.end_lineno==item.lineno else len(line)
                        result.append({'line':item.lineno,'column':column,'end_column':end,'symbol':name,'severity':'hint','code':'H101','message':f'Импорт «{name}» не используется явно.'})
                        if len(result)>=200:return result
    return result[:200]


def analyze(request):
    source = request.get('source','')
    if len(source)>400000: return {'items':[], 'limited':True,'message':'Анализ ограничен 400 000 символами.'}
    action=request.get('action','diagnose')
    if action=='diagnose':
        try:
            from .syntax import spans
        except ImportError:
            from syntax import spans
        try:
            from .code_edits import diagnostics_context
        except ImportError:
            from code_edits import diagnostics_context
        return {'items':diagnostics_context(diagnose(source,request.get('path') or 'untitled.py'),source,request.get('editor'),request.get('revision',0)), 'spans':spans(source)}
    if action in ('goto', 'symbols'):
        try:
            from .navigation import resolve_definition, symbols
        except ImportError:
            from navigation import resolve_definition, symbols
        return resolve_definition(request) if action == 'goto' else symbols(source)
    import jedi
    environment = None
    executable=request.get('interpreter')
    if executable and Path(executable).is_file():
        environment=jedi.create_environment(executable,safe=False)
    project_path=request.get('project')
    project=jedi.Project(project_path,smart_sys_path=False) if project_path else None
    script=jedi.Script(code=source,path=request.get('path') or None,environment=environment,project=project)
    line,column=request.get('line',1),request.get('column',0)
    if action=='complete':
        items=[{'name':c.name,'suffix':c.complete,'type':c.type,'detail':c.description} for c in script.complete(line,column)[:120]]
        return {'items':items}
    if action=='signatures':
        return {'items':[{'text':s.to_string(),'index':s.index} for s in script.get_signatures(line,column)]}
    if action=='goto':
        return {'items':[{'path':str(n.module_path) if n.module_path else None,'line':n.line,'column':n.column,'name':n.name} for n in script.goto(line,column,follow_imports=True,follow_builtin_imports=False)]}
    return {'items':[]}


def main():
    for raw in sys.stdin:
        try:
            request=json.loads(raw)
            response={'id':request.get('id'),'revision':request.get('revision'),'action':request.get('action'),**analyze(request)}
        except BaseException as exc:
            response={'id':locals().get('request',{}).get('id'),'error':f'{type(exc).__name__}: {exc}','items':[]}
        print(json.dumps(response,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
