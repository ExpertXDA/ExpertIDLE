"""Explicit private .eidtrace export/import, bounded ZIP + JSON, never extraction."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
import zipfile
import zlib

from .trace_data import TraceStore,TraceFormatError,portable_path,validate_value,MAX_EVENT_BYTES
from .worker_protocol import ProtocolLimits,ProtocolError,validate_data

MAX_ARCHIVE_BYTES=32*1024*1024
MAX_MANIFEST_BYTES=256*1024
MAX_SOURCE_BYTES=2*1024*1024
_SOURCE=re.compile(r'sources/[0-9a-f]{64}\.py\Z')
_HASH=re.compile(r'[0-9a-f]{64}\Z')


def _bad(message='Invalid recorded-state archive'):raise TraceFormatError(message)


def _keys(value,required,optional=()):
    if type(value) is not dict or set(required)-set(value) or set(value)-set(required)-set(optional):_bad()


def _integer(value,low=0,high=MAX_ARCHIVE_BYTES):
    if type(value) is not int or not low<=value<=high:_bad()


def _text(value,maximum):
    if type(value) is not str or len(value)>maximum:_bad()
    try:value.encode('utf-8')
    except UnicodeError:_bad()


def _hash(value):
    if type(value) is not str or _HASH.fullmatch(value) is None:_bad()


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:_bad('Duplicate archive JSON key')
        result[key]=value
    return result


def _manifest(raw):
    if len(raw)>MAX_MANIFEST_BYTES:_bad('Trace manifest is too large')
    try:
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=_pairs,parse_constant=lambda value:_bad())
        validate_data(data,ProtocolLimits(max_frame_bytes=MAX_MANIFEST_BYTES,max_depth=16,max_nodes=16384,max_string_bytes=16384))
    except (ValueError,UnicodeError,RecursionError,ProtocolError):_bad('Invalid trace manifest JSON')
    _keys(data,('format','version','run_id','sources','events','summary','context'))
    if data['format']!='eidtrace' or type(data['version']) is not int or data['version']!=1:_bad('Unsupported trace format version')
    if type(data['run_id']) is not str or re.fullmatch(r'[0-9a-f]{32}',data['run_id']) is None:_bad()
    sources=data['sources']
    if type(sources) is not dict or len(sources)>128:_bad()
    for path,entry in sources.items():
        portable_path(path);_keys(entry,('entry','bytes','sha256'))
        if type(entry['entry']) is not str or _SOURCE.fullmatch(entry['entry']) is None:_bad()
        _integer(entry['bytes'],0,MAX_SOURCE_BYTES);_hash(entry['sha256'])
        if entry['entry']!='sources/'+entry['sha256']+'.py':_bad()
    events=data['events'];_keys(events,('entry','bytes','sha256','count'))
    if events['entry']!='events.jsonl':_bad()
    _integer(events['bytes']);_integer(events['count'],0,1000000);_hash(events['sha256'])
    summary=data['summary'];_keys(summary,('event_count','partial_trace','reason','program_status','scope','python','platform','thread_id'),('exception','exit'))
    _integer(summary['event_count'],0,1000000)
    if summary['event_count']!=events['count'] or type(summary['partial_trace']) is not bool:_bad()
    if summary['reason'] is not None:_text(summary['reason'],64)
    if summary['partial_trace']!=(summary['reason'] is not None):_bad()
    if summary['program_status'] not in ('completed','error','exited','cancelled','failed','unknown'):_bad()
    if summary['scope']!='main_thread':_bad('Unsupported trace thread scope')
    _text(summary['python'],64);_text(summary['platform'],64)
    if summary['thread_id'] is not None:_integer(summary['thread_id'],0,2**63-1)
    if 'exit' in summary:
        if summary['program_status']!='exited':_bad()
        validate_value(summary['exit'])
    if 'exception' in summary:
        if summary['program_status']!='error':_bad()
        exception=summary['exception'];_keys(exception,('type','value','frames'),('arguments','syntax_line'))
        _text(exception['type'],128);validate_value(exception['value'])
        if 'arguments' in exception:validate_value(exception['arguments'])
        if 'syntax_line' in exception and exception['syntax_line'] is not None:_integer(exception['syntax_line'],1,0xffffffff)
        if type(exception['frames']) is not list or len(exception['frames'])>32:_bad()
        for frame in exception['frames']:
            _keys(frame,('path','line','function'));portable_path(frame['path']);_integer(frame['line'],0,0xffffffff);_text(frame['function'],256)
    context=data['context'];_keys(context,('document_id','revision','arguments'))
    if context['document_id'] is not None:
        if type(context['document_id']) is not str or re.fullmatch(r'[0-9a-f]{32}',context['document_id']) is None:_bad()
    _integer(context['revision'],0,2**63-1)
    if type(context['arguments']) is not list or len(context['arguments'])>64:_bad()
    for arg in context['arguments']:_text(arg,4096)
    return data


def _read(archive,info,maximum):
    if info.file_size>maximum:_bad('Trace entry is too large')
    with archive.open(info) as stream:raw=stream.read(maximum+1)
    if len(raw)!=info.file_size or len(raw)>maximum:_bad('Trace entry size mismatch')
    return raw


@contextmanager
def _container(path):
    # Reject a huge central directory BEFORE ZipFile allocates one ZipInfo per
    # entry. A 32 MiB file can otherwise describe hundreds of thousands of them.
    # Our bounded format needs neither ZIP64, multi-disk nor archive comments.
    with Path(path).open('rb') as stream:
        size=os.fstat(stream.fileno()).st_size
        if not 22<=size<=MAX_ARCHIVE_BYTES:_bad('Trace file is too large or empty')
        stream.seek(-22,2);tail=stream.read(22)
        signature,disk,cd_disk,disk_count,count,cd_size,cd_offset,comment=struct.unpack('<4s4H2IH',tail)
        if signature!=b'PK\x05\x06' or disk or cd_disk or disk_count!=count or comment or not 2<=count<=130:
            _bad('Unsupported trace directory')
        if cd_size>128*1024 or cd_offset+cd_size!=size-22:_bad('Invalid trace directory bounds')
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            if len(archive.infolist())!=count:_bad('Trace directory count mismatch')
            yield archive


def save_trace(path,store,*,allow_private=False,replace=False,context=None):
    """Caller must show the privacy warning and explicitly confirm the export."""
    if allow_private is not True:raise PermissionError('Trace values can contain passwords. Explicit private-data export confirmation is required.')
    if type(replace) is not bool:raise ValueError('Invalid overwrite option')
    if type(store) is not TraceStore or not store.closed:raise ValueError('Finish the recorded run before exporting')
    context={'document_id':None,'revision':0,'arguments':[]} if context is None else context
    summary=store.summary or {}
    manifest={'format':'eidtrace','version':1,'run_id':store.run_id,'sources':{},'events':{},
        'summary':{'event_count':len(store),'partial_trace':store.partial,'reason':store.reason,
            'program_status':summary.get('program_status','unknown'),'scope':'main_thread',
            'python':summary.get('python','unknown'),'platform':summary.get('platform','unknown'),'thread_id':store.thread_id},'context':context}
    for name in ('exception','exit'):
        if name in summary:manifest['summary'][name]=summary[name]
    source_entries={};total=0
    for source_path,source in store.sources.items():
        raw=source.encode('utf-8');digest=hashlib.sha256(raw).hexdigest();name='sources/'+digest+'.py'
        manifest['sources'][source_path]={'entry':name,'bytes':len(raw),'sha256':digest}
        if name not in source_entries:source_entries[name]=source;total+=len(raw)
    digest=hashlib.sha256();size=0
    for raw in store.raw:digest.update(raw);digest.update(b'\n');size+=len(raw)+1
    manifest['events']={'entry':'events.jsonl','bytes':size,'sha256':digest.hexdigest(),'count':len(store)}
    encoded=json.dumps(manifest,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')
    _manifest(encoded);total+=size+len(encoded)
    if total>MAX_ARCHIVE_BYTES:raise ValueError('Trace export exceeds 32 MiB uncompressed data')
    destination=Path(path)
    # Stage beside the destination for atomic replacement on the same volume.
    fd,temporary=tempfile.mkstemp(prefix='.eidtrace-',suffix='.tmp',dir=destination.parent)
    os.close(fd);temporary=Path(temporary);created=False
    try:
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=False) as archive:
            archive.writestr('manifest.json',encoded)
            for name,source in source_entries.items():archive.writestr(name,source.encode('utf-8'))
            with archive.open('events.jsonl','w') as stream:
                for raw in store.raw:stream.write(raw);stream.write(b'\n')
        if temporary.stat().st_size>MAX_ARCHIVE_BYTES:raise ValueError('Trace export exceeds 32 MiB file size')
        if replace:
            os.replace(temporary,destination)
        else:
            # Exclusive creation never overwrites a file appearing after a UI
            # file-picker check; this also works without filesystem hardlinks.
            with destination.open('xb') as target:
                created=True
                with temporary.open('rb') as source:
                    while chunk:=source.read(65536):target.write(chunk)
    except BaseException:
        if created:destination.unlink(missing_ok=True)
        raise
    finally:temporary.unlink(missing_ok=True)


def load_trace(path,*,max_memory=64*1024*1024):
    """Read an untrusted container without extraction or application imports."""
    path=Path(path)
    store=None
    try:
        with _container(path) as archive:
            entries=archive.infolist()
            if len(entries)>130 or len({info.filename for info in entries})!=len(entries):_bad('Invalid trace entries')
            total=0
            for info in entries:
                if info.filename not in ('manifest.json','events.jsonl') and _SOURCE.fullmatch(info.filename) is None:_bad('Unknown trace resource')
                mode=stat.S_IFMT(info.external_attr>>16)
                if mode not in (0,stat.S_IFREG) or info.is_dir() or info.flag_bits&1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):_bad('Unsupported trace entry')
                total+=info.file_size
                if total>MAX_ARCHIVE_BYTES:_bad('Trace payload exceeds 32 MiB')
            info_by_name={info.filename:info for info in entries}
            if 'manifest.json' not in info_by_name or 'events.jsonl' not in info_by_name:_bad('Incomplete trace archive')
            manifest=_manifest(_read(archive,info_by_name['manifest.json'],MAX_MANIFEST_BYTES))
            expected={'manifest.json','events.jsonl'}|{entry['entry'] for entry in manifest['sources'].values()}
            if set(info_by_name)!=expected:_bad('Trace resources differ from manifest')
            store=TraceStore(manifest['run_id'],max_bytes=max_memory);loaded={}
            for source_path,entry in manifest['sources'].items():
                if info_by_name[entry['entry']].file_size!=entry['bytes']:_bad('Trace source size mismatch')
                if entry['entry'] not in loaded:
                    raw=_read(archive,info_by_name[entry['entry']],MAX_SOURCE_BYTES)
                    if len(raw)!=entry['bytes'] or hashlib.sha256(raw).hexdigest()!=entry['sha256']:_bad('Trace source hash mismatch')
                    loaded[entry['entry']]=raw.decode('utf-8')
                store.add_source(source_path,loaded[entry['entry']])
            descriptor=manifest['events'];info=info_by_name['events.jsonl']
            if info.file_size!=descriptor['bytes']:_bad('Trace event size mismatch')
            digest=hashlib.sha256();total=0
            with archive.open(info) as stream:
                while raw:=stream.readline(MAX_EVENT_BYTES+2):
                    total+=len(raw)
                    if len(raw)>MAX_EVENT_BYTES+1 or not raw.endswith(b'\n') or total>descriptor['bytes']:_bad('Invalid trace event framing')
                    digest.update(raw)
                    if not store.append(raw[:-1]):_bad('Imported trace exceeds memory or event limits')
            if total!=descriptor['bytes'] or digest.hexdigest()!=descriptor['sha256']:_bad('Trace event hash mismatch')
            if manifest['summary']['thread_id']!=store.thread_id:_bad('Trace thread identity mismatch')
            store.finish(manifest['summary']);store.context=manifest['context']
            return store
    except (zipfile.BadZipFile,zipfile.LargeZipFile,UnicodeError,RuntimeError,EOFError,NotImplementedError,struct.error,zlib.error):
        if store is not None:store.clear()
        raise TraceFormatError('Corrupt or unsupported trace archive') from None
    except BaseException:
        if store is not None:store.clear()
        raise
