"""Lightweight revision-bound edit contracts; no parser, Qt or execution imports."""
from __future__ import annotations

import hashlib
import json

MAX_EDITS=2000
MAX_STATIC_SOURCE=400000
EXPLANATIONS={
 'W101':'Статический анализ не нашёл определение имени. Возможны опечатка или пропущенный импорт. Динамические определения анализ может не видеть.',
 'H101':'Импортированное имя не встречается в обычных выражениях AST. Импорт всё равно может иметь побочные эффекты; проверь diff перед удалением.',
 'E001':'Python не смог скомпилировать исходник. Сообщение указывает позицию обнаружения, а причина может быть в предыдущей строке.'}


def verify_file(path,fingerprint):
    if path is None:return {'valid':True}
    if type(path) is not str or type(fingerprint) is not str:return {'valid':False,'message':'Неизвестно исходное состояние файла. Открой его заново перед правкой.'}
    from pathlib import Path
    try:
        with Path(path).open('rb') as stream:raw=stream.read(2*1024*1024+1)
    except OSError:return {'valid':False,'message':'Файл на диске недоступен. Правка не применена.'}
    if len(raw)>2*1024*1024 or hashlib.sha256(raw).hexdigest()!=fingerprint:
        return {'valid':False,'message':'Файл на диске изменился после загрузки. Правка не применена; перечитай файл и повтори действие.'}
    return {'valid':True}


def source_hash(source):return hashlib.sha256(source.encode('utf-8','surrogatepass')).hexdigest()


def checked_edits(source,edits):
    if type(edits) is not list or not 1<=len(edits)<=MAX_EDITS:raise ValueError('Правка содержит слишком много изменений или пуста.')
    result=[]
    for edit in edits:
        if type(edit) is not dict or set(edit)!={'start','end','text'}:raise ValueError('Некорректное изменение исходника.')
        a,b,text=edit['start'],edit['end'],edit['text']
        if type(a) is not int or type(b) is not int or not 0<=a<=b<=len(source) or type(text) is not str or len(text)>65536:
            raise ValueError('Изменение выходит за границы исходника.')
        text.encode('utf-8');result.append(dict(edit))
    result.sort(key=lambda value:(value['start'],value['end']))
    previous=-1
    for edit in result:
        if edit['start']<previous:raise ValueError('Перекрывающиеся изменения не применяются.')
        previous=edit['end']
    return result


def apply_edits(source,edits):
    edits=checked_edits(source,edits);parts=[];previous=0
    for edit in edits:parts.extend((source[previous:edit['start']],edit['text']));previous=edit['end']
    parts.append(source[previous:]);return ''.join(parts)


def diagnostics_context(items,source,document_id=None,revision=0):
    digest=source_hash(source);result=[]
    for item in items[:200]:
        value=dict(item);identity=[document_id,revision,digest,value.get('code'),value.get('line'),value.get('column'),value.get('symbol')]
        value.update(document_id=document_id,revision=revision,source_hash=digest,
            diagnostic_id=hashlib.sha256(json.dumps(identity,ensure_ascii=True).encode()).hexdigest()[:24],
            range={'start':{'line':value['line'],'column':value['column']},
                   'end':{'line':value.get('end_line',value['line']),'column':value.get('end_column',value['column']+1)}})
        result.append(value)
    return result
