"""Bounded, token-free overview index. Worker only; no Qt or source execution."""
from __future__ import annotations
from array import array
import base64
import re
import struct
import sys

LAYERS=('error','warning','search','breakpoint','debug','git_added','git_modified','git_deleted','bookmark','trace')
MAX_BINS=4096
MAX_EVENTS=1_000_000
RECORD=struct.Struct('!II')
_NONSPACE=re.compile(r'\S')
_HEADER=re.compile(r'(?:async\s+)?(?:def|class|if|elif|else|for|while|try|except|finally|with|match|case)\b')


def geometry(height,lines,dpr=1.):
    """Logical plot height and physical buckets; no minimum scale hiding EOF."""
    plot=max(1.,min(max(1.,height-12.),max(1,lines)*3.6))
    return plot,max(1,min(MAX_BINS,round(plot*dpr)))


def line_at(y,height,lines):
    plot,_=geometry(height,lines)
    return max(1,min(lines,int(max(0.,y-6.)/plot*lines)+1))


def index(source,events,line_count,bins,*,partial=False,markers_only=False,search=None):
    if type(source) is not str or type(line_count) is not int or not 1<=line_count<=100_000_000:raise ValueError('Invalid overview source.')
    if type(bins) is not int or not 1<=bins<=MAX_BINS:raise ValueError('Invalid overview height.')
    actual=source.count('\n')+1
    if actual>line_count or (not partial and not markers_only and actual!=line_count):raise ValueError('Overview line count mismatch.')
    if len(events)!=len(LAYERS) or sum(len(e)//RECORD.size for e in events)>MAX_EVENTS:raise ValueError('Too many overview events.')
    code=bytearray(bins*3);start=0;line=0
    while not markers_only and start<=len(source):
        end=source.find('\n',start)
        if end<0:end=len(source)
        match=_NONSPACE.search(source,start,end)
        if match:
            first=match.start();text=source[first:min(end,first+110)].rstrip();bucket=min(bins-1,line*bins//line_count)
            left=7+min(40,first-start);right=min(64,left+max(1,round(len(text)*.65)))
            role=2 if text.startswith('#') else 4 if _HEADER.match(text) else 1
            offset=bucket*3
            code[offset]=min(code[offset],left) if code[offset+2] else left
            code[offset+1]=max(code[offset+1],right);code[offset+2]|=role
        line+=1
        if end==len(source):break
        start=end+1
    counts=array('Q',[0])*(len(LAYERS)*bins);totals=[];discarded=0
    for layer,raw in enumerate(events):
        if len(raw)%RECORD.size:raise ValueError('Malformed overview events.')
        total=0
        for number,weight in RECORD.iter_unpack(raw):
            if not 1<=number<=line_count or not weight:discarded+=1;continue
            bucket=min(bins-1,(number-1)*bins//line_count)
            counts[layer*bins+bucket]+=weight;total+=weight
        totals.append(total)
    if search is not None:
        from .workbench import compile_search
        if type(search) is not dict or set(search)!={'needle','case','whole','regex'} or type(search.get('needle')) is not str or not search['needle']:
            raise ValueError('Invalid overview search.')
        if any(type(search[key]) is not bool for key in ('case','whole','regex')):raise ValueError('Invalid overview search options.')
        pattern=compile_search(**search);layer=LAYERS.index('search');offset=layer*bins
        for bucket in range(bins):counts[offset+bucket]=0
        # QTextDocument.toPlainText normalizes these display characters. Their
        # codepoint lengths stay unchanged; count only native block delimiters
        # in the raw source, so soft line breaks do not shift markers.
        corpus=source.replace('\u2028','\n').replace('\u00a0',' ');number=1;previous=0;total=0
        for match in pattern.finditer(corpus):
            position=match.start();number+=source.count('\n',previous,position);previous=position
            counts[offset+min(bins-1,(number-1)*bins//line_count)]+=1;total+=1
        totals[layer]=total
    if sys.byteorder=='little':counts.byteswap()
    return {'bins':bins,'lines':line_count,'partial':bool(partial),'search_complete':search is None or not partial,'discarded':discarded,'totals':totals,
            'code':base64.b64encode(code).decode('ascii'),'events':base64.b64encode(counts.tobytes()).decode('ascii')}


def decode(result):
    """Validate compact rows before Qt constructs its raster cache."""
    bins=result.get('bins');lines=result.get('lines')
    if type(bins) is not int or not 1<=bins<=MAX_BINS or type(lines) is not int or not 1<=lines<=100_000_000:raise ValueError('Invalid overview result.')
    for key,limit in (('code',MAX_BINS*4),('events',((MAX_BINS*len(LAYERS)*8+2)//3)*4)):
        if type(result.get(key)) is not str or len(result[key])>limit:raise ValueError('Invalid overview encoded size.')
    code=base64.b64decode(result['code'],validate=True);raw=base64.b64decode(result['events'],validate=True)
    if len(code)!=bins*3 or len(raw)!=bins*len(LAYERS)*8:raise ValueError('Invalid overview buffer sizes.')
    for offset in range(0,len(code),3):
        left,right,mask=code[offset:offset+3]
        if not 0<=left<=right<=64 or not 0<=mask<=7:raise ValueError('Invalid overview primitive.')
    counts=array('Q');counts.frombytes(raw)
    if sys.byteorder=='little':counts.byteswap()
    return code,counts
