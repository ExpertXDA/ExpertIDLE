"""Static source navigation. No import or execution of the edited project.

Offsets at this boundary use Python characters, not Qt's UTF-16 positions.
Open project buffers are mapped into a disposable read-only analysis workspace;
Jedi receives source text and only loads safe static files from the real project.
"""
from __future__ import annotations
import ast
import contextlib
import hashlib
import io
import keyword
import tokenize
from pathlib import Path
import tempfile

MAX_SOURCE = 400000
MAX_BUFFERS = 30
MAX_OVERLAY = 2_000_000
MAX_DEFINITIONS = 30


def source_hash(source: str) -> str:
    return hashlib.sha256(source.encode('utf-8', 'surrogatepass')).hexdigest()


def identifier_ranges(source: str) -> dict[int, list[tuple[int, int, str]]]:
    """Token-aware hit testing: comments, strings and keywords aren't links."""
    result = {}
    if len(source) > MAX_SOURCE:
        return result
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.NAME and not keyword.iskeyword(token.string):
                result.setdefault(token.start[0], []).append((token.start[1], token.end[1], token.string))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # Already lexed identifiers are still useful during incomplete edits.
    return result


def symbols(source: str) -> dict:
    """Functions, async functions and classes in their actual lexical scope."""
    if len(source) > MAX_SOURCE:
        return {'items': [], 'limited': True, 'message': 'Файл слишком большой для навигации.'}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        return {'items': [], 'message': 'Список символов недоступен, пока в файле есть синтаксическая ошибка: ' + str(exc)}
    result = []
    lines = source.splitlines()
    class Visitor(ast.NodeVisitor):
        def __init__(self): self.scope = []
        def visit_definition(self, node):
            if len(result) >= 1000: return
            # AST columns are UTF-8; definition positions passed to Qt are Unicode.
            column = len(lines[node.lineno-1].encode('utf-8')[:node.col_offset].decode('utf-8', 'ignore'))
            prefix = 'class ' if isinstance(node, ast.ClassDef) else 'async def ' if isinstance(node, ast.AsyncFunctionDef) else 'def '
            line = lines[node.lineno-1]
            name_column = line.find(node.name, column + len(prefix))
            result.append({'name': node.name, 'qualified': '.'.join([*self.scope, node.name]),
                           'line': node.lineno, 'column': max(column, name_column),
                           'type': 'class' if isinstance(node, ast.ClassDef) else 'function'})
            self.scope.append(node.name); self.generic_visit(node); self.scope.pop()
        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_definition
    Visitor().visit(tree)
    return {'items': result, 'limited': len(result) >= 1000}


@contextlib.contextmanager
def analysis_workspace(request):
    """Mirror dirty buffers only. Copy package initializers as text, never run them.

    All output paths are mapped back to the original project. No project file,
    including an unsaved editor buffer, is ever saved or overwritten here.
    """
    project = Path(request['project']).resolve() if request.get('project') else None
    original = Path(request['path']).resolve() if request.get('path') else None
    buffers = request.get('buffers', [])
    if not isinstance(buffers, list) or len(buffers) > MAX_BUFFERS:
        raise ValueError('Слишком много открытых буферов для навигации.')
    accepted = {}; total = 0
    for item in buffers:
        if not isinstance(item, dict) or not isinstance(item.get('source'), str) or not item.get('path'): continue
        p = Path(item['path']).resolve()
        if not project or not p.is_relative_to(project): continue
        text = item['source']; total += len(text)
        if len(text) > MAX_SOURCE or total > MAX_OVERLAY:
            raise ValueError('Открытые буферы слишком велики для совместного анализа.')
        if p.suffix not in ('.py', '.pyw', '.pyi'): continue
        accepted[p] = text
    if original and project and original.is_relative_to(project):
        accepted[original] = request.get('source', '')
    if not accepted or not project:
        yield original, project, None, {}
        return
    with tempfile.TemporaryDirectory(prefix='expertidle-navigation-') as tmp:
        mirror = Path(tmp)
        for path, text in accepted.items():
            target = mirror / path.relative_to(project)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Python encoding cookies can describe the original disk encoding.
            # Here Jedi gets UTF-8 through its reader: keep cookies consistent.
            import re
            lines = text.splitlines(keepends=True)
            for i in range(min(2, len(lines))):
                lines[i] = re.sub(r'(?<=coding)([:=]\s*)[-\w.]+', r'\1utf-8', lines[i])
            target.write_text(''.join(lines), encoding='utf-8')
        # Preserve package lookup for relative imports. Only text initializers
        # are copied; sibling imports still resolve through the real project.
        for path in list(accepted):
            parent = path.parent
            while parent != project and parent.is_relative_to(project):
                init = parent / '__init__.py'
                dest = mirror / init.relative_to(project)
                if init.is_file() and not dest.exists() and init.stat().st_size <= MAX_SOURCE:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(init.read_bytes())
                parent = parent.parent
        # A shadowed package must also see its unchanged siblings. Follow only
        # statically spelled project imports, under strict file/byte limits;
        # never copy a whole project or import it to discover dependencies.
        analyzed_sources=dict(accepted)
        queued = list(accepted.items()); visited = set(); copied_bytes = sum(len(v.encode('utf-8')) for v in accepted.values())
        def import_nodes(text):
            try:return [n for n in ast.walk(ast.parse(text)) if isinstance(n,(ast.Import,ast.ImportFrom))]
            except (SyntaxError,ValueError):
                nodes=[]
                for line in text.splitlines():
                    if line.lstrip().startswith(('import ','from ')):
                        try:nodes.extend(n for n in ast.parse(line.strip()).body if isinstance(n,(ast.Import,ast.ImportFrom)))
                        except (SyntaxError,ValueError):pass
                return nodes
        def enqueue(candidate):
            nonlocal copied_bytes
            candidate=candidate.resolve()
            if candidate in visited or candidate in accepted or not candidate.is_relative_to(project):return
            if not candidate.is_file():return
            if len(visited)+len(accepted)>=128 or candidate.stat().st_size>MAX_SOURCE:return
            raw=candidate.read_bytes()
            if copied_bytes+len(raw)>MAX_OVERLAY:return
            copied_bytes+=len(raw)
            try:
                with tokenize.open(candidate) as stream:text=stream.read()
            except (UnicodeError,SyntaxError,OSError):return
            target=mirror/candidate.relative_to(project);target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw);queued.append((candidate,text));visited.add(candidate);analyzed_sources[candidate]=text
        for path in accepted:
            parent=path.parent
            while parent!=project and parent.is_relative_to(project):
                enqueue(parent/'__init__.py');parent=parent.parent
        at=0
        while at<len(queued) and at<128:
            current,text=queued[at];at+=1
            for node in import_nodes(text):
                if isinstance(node,ast.Import):names=[alias.name for alias in node.names];base=project
                else:
                    base=current.parent if node.level else project
                    for _ in range(max(0,node.level-1)):base=base.parent
                    names=[node.module or '']
                    names += [((node.module+'.') if node.module else '')+alias.name for alias in node.names if alias.name!='*']
                for name in names:
                    components=name.split('.') if name else []
                    module=base.joinpath(*components)
                    enqueue(module.with_suffix('.py'));enqueue(module.with_suffix('.pyi'));enqueue(module/'__init__.py')
                    directory=module.parent
                    while directory!=project and directory.is_relative_to(project):
                        enqueue(directory/'__init__.py');directory=directory.parent
        yield (mirror / original.relative_to(project) if original and original.is_relative_to(project) else original), project, mirror, analyzed_sources


def resolve_definition(request) -> dict:
    import jedi
    source = request.get('source', '')
    if len(source) > MAX_SOURCE: return {'items': [], 'limited': True, 'message': 'Анализ ограничен 400 000 символами.'}
    environment = None
    exe = request.get('interpreter')
    if exe and Path(exe).is_file(): environment = jedi.create_environment(exe, safe=False)
    with analysis_workspace(request) as (path, project_root, mirror, buffers):
        # Static package inference only; do not enable unsafe extension loading.
        project = jedi.Project(str(mirror or project_root), smart_sys_path=False,
                              added_sys_path=[str(x) for x in (mirror, project_root) if x],
                              load_unsafe_extensions=False) if (mirror or project_root) else None
        script = jedi.Script(code=source, path=path, environment=environment, project=project)
        line, column = request.get('line', 1), request.get('column', 0)
        declared = script.goto(line, column, follow_imports=True, follow_builtin_imports=False)
        # For "callback = function" the implementation is more useful than the
        # assignment. For plain data names, preserve goto-to-definition semantics.
        inferred = script.infer(line, column, prefer_stubs=False)
        callables = [n for n in inferred if n.type in ('function', 'class')]
        names = callables or declared or inferred
        items = []; seen = set()
        for name in names:
            p = Path(name.module_path).resolve() if name.module_path else None
            if p and mirror and p.is_relative_to(mirror): p = project_root / p.relative_to(mirror)
            local = p is None and name.module_name == '__main__' and bool(name.line)
            if not name.line or (p is None and not local): continue
            if p and p.suffix.lower() not in ('.py', '.pyw', '.pyi'): continue
            key = (str(p) if p else None, name.line, name.column)
            if key in seen: continue
            seen.add(key)
            item = {'path': str(p) if p else None, 'line': name.line, 'column': name.column or 0,
                    'name': name.name, 'type': name.type, 'qualified': name.full_name or name.name,
                    'local': local, 'stub': bool(p and p.suffix == '.pyi')}
            # A later edit of an open destination must never jump to stale lines.
            if p in buffers: item['source_hash'] = source_hash(buffers[p])
            elif local: item['source_hash'] = source_hash(source)
            items.append(item)
            if len(items) >= MAX_DEFINITIONS: break
        return {'items': items, 'message': '' if items else 'Исходный код определения не найден. Возможен динамический объект или нативная функция.'}
