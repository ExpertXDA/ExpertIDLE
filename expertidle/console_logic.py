"""Toolkit-independent interactive-shell editing rules.

Only classify input here. Never execute user expressions for indentation or
completion. Python execution remains in the selected interpreter process.
"""
from __future__ import annotations
import ast
import codeop
import io
import re
import tokenize
from dataclasses import dataclass

COMPOUND = re.compile(r'^(?:async\s+)?(?:if|elif|else|for|while|def|class|try|except\*?|finally|with|match|case)\b')
CLAUSES = {'else': ('if', 'elif', 'for', 'while', 'try', 'except'),
           'elif': ('if', 'elif'), 'except': ('try', 'except'),
           'finally': ('try', 'except', 'else'), 'case': ('match', 'case')}
IGNORED = {tokenize.ENCODING, tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
           tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}


def tokens(source: str) -> list[tokenize.TokenInfo]:
    result = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            result.append(token)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # Incomplete drafts are normal. Retain tokens preceding the error.
    return result


def bracket_stack(source: str) -> list[tokenize.TokenInfo]:
    stack = []
    for token in tokens(source):
        if token.type != tokenize.OP:
            continue
        if token.string in '([{':
            stack.append(token)
        elif token.string in ')]}' and stack:
            if stack[-1].string == {')':'(', ']':'[', '}':'{'}[token.string]:
                stack.pop()
    return stack


def bracket_pairs(source: str) -> dict[int, int]:
    if len(source)>300000:return {}
    offsets=[0]
    for line in source.splitlines(True):offsets.append(offsets[-1]+len(line))
    stack=[];pairs={}
    for token in tokens(source):
        if token.type!=tokenize.OP or token.string not in ('(',')','[',']','{','}'):continue
        index=offsets[token.start[0]-1]+token.start[1]
        if token.string in '([{':stack.append((token.string,index))
        elif stack and stack[-1][0]=={')':'(',']':'[','}':'{'}[token.string]:
            _,other=stack.pop();pairs[index]=other;pairs[other]=index
    return pairs


def leading_width(line: str, width: int = 4) -> int:
    expanded = line.expandtabs(width)
    return len(expanded) - len(expanded.lstrip(' '))


def next_indent(source: str, width: int = 4) -> str:
    """Indent the next physical line using tokens, not a naive endswith(':')."""
    width = max(1, min(8, int(width)))
    try:
        list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError as exc:
        if 'multi-line string' in str(exc):return ''
    except (IndentationError,SyntaxError):pass
    lines = source.split('\n')
    last = lines[-1]
    base = leading_width(last, width)
    stack = bracket_stack(source)
    ts = tokens(source)
    if stack:
        opener = stack[-1]
        # Align a continuation with the first argument if one exists on this line.
        following = [t for t in ts if t.start >= opener.end and t.type not in IGNORED
                     and t.start[0] == opener.start[0]]
        if following:
            indent = following[0].start[1]
        else:
            indent = leading_width(lines[opener.start[0]-1], width) + width
        return ' ' * min(120, indent)
    meaningful = [t for t in ts if t.type not in IGNORED and t.start[0] == len(lines)]
    if meaningful and meaningful[-1].type == tokenize.OP and meaningful[-1].string == ':':
        return ' ' * (base + width)
    if meaningful and meaningful[0].type == tokenize.NAME and meaningful[0].string in ('return', 'raise', 'break', 'continue', 'pass'):
        return ' ' * max(0, base-width)
    if last.rstrip().endswith('\\'):
        return ' ' * (base+width)
    return ' ' * base


def align_clause(source: str, width: int = 4) -> str:
    """Align a freshly typed elif/else/except/finally/case with its nearest owner.

    Never dedent an explicit already-correct lower level. Called only on newline
    or on the header's colon, not while inserting an arbitrary pasted document.
    """
    lines = source.split('\n')
    if len(lines) < 2 or bracket_stack(source):
        return source
    last = lines[-1]
    match = re.match(r'\s*(elif|else|except|finally|case)\b', last)
    if not match:
        return source
    # A keyword inside an unfinished triple-quoted string is not a header.
    ts = tokens(source)
    last_tokens = [t for t in ts if t.start[0] == len(lines) and t.type not in IGNORED]
    if not last_tokens or last_tokens[0].type != tokenize.NAME:
        return source
    clause = match.group(1)
    current = leading_width(last, width)
    for line in reversed(lines[:-1]):
        header = re.match(r'\s*(?:async\s+)?(if|elif|for|while|try|except|else|match|case)\b.*:\s*(?:#.*)?$', line)
        if not header:
            continue
        candidate = leading_width(line, width)
        if candidate > current:
            continue
        if header.group(1) in CLAUSES[clause]:
            desired = candidate + (width if clause == 'case' and header.group(1) == 'match' else 0)
            if desired <= current:
                lines[-1] = ' ' * desired + last.lstrip(' \t')
                return '\n'.join(lines)
    return source


def has_compound(source: str) -> bool:
    try:
        module = ast.parse(source)
        compound = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.FunctionDef,
                    ast.AsyncFunctionDef, ast.ClassDef, ast.Try, ast.With, ast.AsyncWith,
                    ast.Match, ast.TryStar)
        return any(isinstance(node, compound) for node in module.body)
    except (SyntaxError, ValueError):
        return any(COMPOUND.match(line.strip()) or line.lstrip().startswith('@')
                   for line in source.splitlines() if line.strip())


@dataclass(frozen=True)
class EnterAction:
    submit: bool
    source: str
    indent: str = ''


def enter_action(source: str, width: int = 4, *, force: bool = False) -> EnterAction:
    """Enter submits simple statements; an empty continuation line ends a suite.

    compile_command is for completeness only. A syntax error is still submitted
    to the selected Python, so that its own diagnostic/version is authoritative.
    """
    if force:
        return EnterAction(True, source.rstrip('\n'))
    aligned = align_clause(source, width)
    if not aligned.strip():
        return EnterAction(True, '')
    last_blank = not aligned.split('\n')[-1].strip()
    try:
        complete = codeop.compile_command(aligned + '\n', '<console>', 'exec') is not None
    except (SyntaxError, OverflowError, ValueError):
        # Missing a suite body is incomplete, otherwise show the real error.
        if aligned.rstrip().endswith(':'):
            complete = False
        else:
            return EnterAction(True, aligned)
    if not complete:
        return EnterAction(False, aligned, next_indent(aligned, width))
    if has_compound(aligned) and not last_blank:
        return EnterAction(False, aligned, next_indent(aligned, width))
    return EnterAction(True, aligned.rstrip() if last_blank else aligned)


def strip_prompts(text: str) -> str:
    """Remove shell prompts only when all non-empty lines are prompt-prefixed."""
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    meaningful = [line for line in lines if line.strip()]
    if meaningful and all(re.match(r'^(>>>|\.\.\.)(?: |$)', line) for line in meaningful):
        return '\n'.join(re.sub(r'^(>>>|\.\.\.)(?: |$)', '', line) for line in lines)
    return '\n'.join(lines)


class History:
    """Bounded command history with draft restoration; stdin is never recorded."""
    def __init__(self, entries=(), limit=300):
        self.limit = limit
        self.entries = [x for x in entries if isinstance(x, str) and x.strip()][-limit:]
        self.index = len(self.entries)
        self.draft = ''

    def add(self, source: str):
        if source.strip() and (not self.entries or self.entries[-1] != source):
            self.entries.append(source)
            del self.entries[:-self.limit]
        self.index = len(self.entries)
        self.draft = ''

    def move(self, delta: int, current: str) -> str:
        if self.index == len(self.entries):
            self.draft = current
        self.index = max(0, min(len(self.entries), self.index+delta))
        return self.entries[self.index] if self.index < len(self.entries) else self.draft
