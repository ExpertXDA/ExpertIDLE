"""Unicode-safe syntax spans for Qt; tokenize does not execute source."""
from __future__ import annotations
import builtins
import io
import keyword
import operator
import token
import tokenize


def qt_offset(text, python_index):
    if text.isascii():return slice(None,python_index).indices(len(text))[1]
    return len(text[:python_index].encode('utf-16-le', 'surrogatepass')) // 2


def qt_offsets(text, python_indices):
    """Map several boundaries in one pass instead of re-encoding every prefix."""
    positions=sorted(set(python_indices))
    if any(type(p) is not int or not 0<=p<=len(text) for p in positions):raise ValueError('Invalid Python text boundary.')
    if text.isascii():return {position:position for position in positions}
    result={};previous=0;offset=0
    for position in positions:
        offset+=len(text[previous:position].encode('utf-16-le','surrogatepass'))//2
        result[position]=offset;previous=position
    return result


def python_offset(text, qt_index):
    index=operator.index(max(0,qt_index))
    if text.isascii():return min(len(text),index)
    # A Python prefix of at most N characters contains the first N UTF-16
    # units. Avoid copying a large untouched suffix on every caret movement.
    prefix=text[:index]
    if prefix.isascii():return len(prefix)
    raw = prefix.encode('utf-16-le', 'surrogatepass')[:index*2]
    return len(raw.decode('utf-16-le', 'ignore'))


def spans(source, maximum=40000):
    result=[]
    try:
        tokens=tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            category=None
            if tok.type==tokenize.COMMENT: category='comment'
            elif tok.type in (tokenize.STRING,getattr(token,'FSTRING_START',-10),getattr(token,'FSTRING_MIDDLE',-11),getattr(token,'FSTRING_END',-12)):category='string'
            elif tok.type==tokenize.NUMBER:category='number'
            elif tok.type==tokenize.NAME:
                if keyword.iskeyword(tok.string) or keyword.issoftkeyword(tok.string):category='keyword'
                elif tok.string in vars(builtins):category='builtin'
            elif tok.type==tokenize.OP and tok.string in '()[]{}':category='bracket'
            if category:
                result.append([*tok.start,*tok.end,category])
                if len(result)>=maximum:break
    except (tokenize.TokenError,IndentationError,SyntaxError):
        pass
    return result
