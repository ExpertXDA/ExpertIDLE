"""Lazy background trace consumer. No Qt, GUI JSON parsing or periodic idle poll."""
from __future__ import annotations

from bisect import bisect_right
import base64
from collections import deque
import hashlib
import re
import threading
import uuid
from pathlib import Path

from .trace_data import TraceStore,TraceFormatError,portable_path
from .worker_manager import WorkerManager,WorkerLimits


class TraceBusy(RuntimeError):pass


class TraceService:
    def __init__(self,*,notify=None,idle_seconds=3.):
        self.notify=notify;self.idle_seconds=idle_seconds
        self._condition=threading.Condition();self._queue=deque();self._pending=set();self._responses=deque()
        self._state=None;self._woken=False;self._thread=None;self._closed=False
        self._notification_pending=False
        self._manager=WorkerManager(limits=WorkerLimits(max_workers=1,max_tasks=2,max_results=4),notify=self._wake)
        self._store=None;self._job=None;self._buffer=None;self._run_id=None;self._context={};self._discard=False
        self._source_pending={};self._source_warning=False

    def _wake(self):
        with self._condition:self._woken=True;self._condition.notify_all()

    def submit(self,action,**payload):
        if action not in ('start','cancel','clear','page','select','source','search','hotspots','insights','import','save'):raise ValueError('Unknown trace command')
        with self._condition:
            if self._closed:raise RuntimeError('Trace service is closed')
            if len(self._pending)>=16:raise TraceBusy('Trace command queue is full')
            identity=uuid.uuid4().hex;self._pending.add(identity);self._queue.append((identity,action,payload))
            if self._thread is None:
                self._thread=threading.Thread(target=self._loop,daemon=True,name='ExpertIDLE-trace-consumer');self._thread.start()
            self._condition.notify_all()
        return identity

    def _notify(self):
        with self._condition:
            callback=self.notify
            if callback is None or self._closed or self._notification_pending:return
            if self._state is None and not self._responses:return
            self._notification_pending=True
        callback()

    def _publish_state(self,status,**extra):
        with self._condition:
            self._state={'run_id':self._run_id,'context':dict(self._context),'status':status,
                'count':len(self._store) if self._store is not None else 0,
                'partial':self._store.partial if self._store is not None else False,
                'reason':self._store.reason if self._store is not None else None,**extra}
            self._state['source_warning']=self._source_warning
        self._notify()

    def drain(self):
        with self._condition:
            responses=list(self._responses);self._responses.clear()
            for response in responses:self._pending.discard(response['id'])
            state=self._state;self._state=None
            self._notification_pending=False
        return responses,state

    def _loop(self):
        try:
            while True:
                with self._condition:
                    if self._closed:return
                    if not self._queue and not self._woken:
                        self._condition.wait(None if self._job is not None else self.idle_seconds)
                        if not self._queue and not self._woken and self._job is None:
                            self._thread=None;return
                        continue
                    command=self._queue.popleft() if self._queue else None;self._woken=False
                if command is not None:
                    identity,action,payload=command
                    try:response={'id':identity,'action':action,'value':self._command(action,payload),'run_id':self._run_id}
                    except (OSError,ValueError,RuntimeError,IndexError,TypeError) as exc:
                        response={'id':identity,'action':action,'error':str(exc)[:1000],'run_id':self._run_id}
                    with self._condition:self._responses.append(response)
                    self._notify()
                self._consume()
        finally:
            with self._condition:
                if self._thread is threading.current_thread():self._thread=None

    def _reset(self):
        if self._store is not None:self._store.clear()
        self._store=None;self._context={};self._run_id=None;self._source_pending.clear();self._source_warning=False

    def _source(self,descriptor):
        if type(descriptor) is not dict or set(descriptor)!= {'path','sha256','bytes','offset','final','data'}:raise TraceFormatError('Invalid source chunk')
        path=portable_path(descriptor['path']);digest=descriptor['sha256'];size=descriptor['bytes'];offset=descriptor['offset']
        if type(digest) is not str or re.fullmatch(r'[0-9a-f]{64}',digest) is None:raise TraceFormatError('Invalid source hash')
        if type(size) is not int or not 0<=size<=2*1024*1024 or type(offset) is not int or not 0<=offset<=size:raise TraceFormatError('Invalid source size')
        if type(descriptor['final']) is not bool or type(descriptor['data']) is not str:raise TraceFormatError('Invalid source chunk')
        try:chunk=base64.b64decode(descriptor['data'],validate=True)
        except (ValueError,TypeError):raise TraceFormatError('Invalid source encoding') from None
        if len(chunk)>48*1024 or offset+len(chunk)>size:raise TraceFormatError('Invalid source chunk size')
        pending=self._source_pending.get(path)
        if pending is None:
            if offset or len(self._source_pending)>=1 or len(self._store.sources)>=128:raise TraceFormatError('Invalid source chunk order')
            pending=(digest,size,bytearray());self._source_pending[path]=pending
        if pending[0]!=digest or pending[1]!=size or len(pending[2])!=offset:raise TraceFormatError('Invalid source chunk order')
        pending[2].extend(chunk)
        if descriptor['final']:
            if len(pending[2])!=size or hashlib.sha256(pending[2]).hexdigest()!=digest:raise TraceFormatError('Source snapshot hash mismatch')
            try:source=bytes(pending[2]).decode('utf-8')
            except UnicodeError:raise TraceFormatError('Invalid source snapshot text') from None
            del self._source_pending[path]
            try:self._store.add_source(path,source)
            except ValueError:self._source_warning=True

    def _command(self,action,p):
        if action=='cancel':
            if self._job is not None:self._manager.cancel(self._job)
            return None
        if action=='clear':
            if self._job is not None:self._manager.cancel(self._job)
            self._discard=True;self._reset();self._publish_state('empty');return None
        if action in ('start','import') and self._job is not None:raise TraceBusy('Дождись остановки текущей записи.')
        if action=='start':
            from .minimap_source import SourceBuffer
            root=Path(p['root']).resolve(strict=True);path=Path(p['path']).resolve();relative=path.relative_to(root).as_posix()
            source=p['source']
            if type(source) is not str or len(source.encode('utf-8'))>2*1024*1024:raise ValueError('Запись ограничена 2 МиБ исходника.')
            self._reset();self._discard=False;self._run_id=p['run_id'];self._context=dict(p['context'])
            budget=16*1024*1024 if p.get('eco') else 64*1024*1024
            self._store=TraceStore(self._run_id,{relative:source},max_bytes=budget)
            self._buffer=SourceBuffer(source,{})
            try:
                self._job=self._manager.submit('trace.run',{'buffer':self._buffer.description,'root':str(root),'path':str(path),
                    'argv':p.get('arguments',[]),'stdin':p.get('stdin',''),
                    'limits':{'events':5000 if p.get('eco') else 25000,'memory':budget//2,'seconds':60.}},
                    interpreter=p['interpreter'],project_id=str(root),document_id=self._context['document_id'],
                    revision=self._context['revision'],run_id=self._run_id,cwd=str(root),timeout=65.)
            except BaseException:
                self._buffer.close();self._buffer=None;self._reset();raise
            self._context.update(path=relative,source_hash=self._store.source_hashes[relative])
            self._publish_state('recording');return {'run_id':self._run_id}
        if action=='import':
            from .trace_archive import load_trace
            loaded=load_trace(p['path']);self._reset();self._store=loaded;self._discard=False;self._run_id=loaded.run_id
            self._context=dict(getattr(loaded,'context',{}))
            if loaded.sources:
                first=next(iter(loaded.sources));self._context.update(path=first,source_hash=loaded.source_hashes[first])
            self._publish_state('loaded',summary=dict(loaded.summary or {}));return {'run_id':self._run_id}
        if self._store is None:raise ValueError('История выполнения пуста.')
        if action=='save':
            if self._job is not None:raise TraceBusy('Сначала заверши запись.')
            from .trace_archive import save_trace
            context={key:self._context.get(key,default) for key,default in (('document_id',None),('revision',0),('arguments',[]))}
            save_trace(p['path'],self._store,allow_private=p.get('allow_private',False),replace=p.get('replace',False),context=context)
            return {'path':str(p['path'])}
        if p.get('run_id')!=self._run_id:raise ValueError('Запрос относится к другой истории.')
        if action=='page':
            start=p['start'];count=p.get('count',64)
            if type(start) is not int or not 0<=start<=len(self._store) or type(count) is not int or not 1<=count<=64:raise ValueError('Invalid trace page')
            return {'start':start,'rows':[self._store.row(i) for i in range(start,min(start+count,len(self._store)))]}
        if action=='source':
            path=p['path'];return {'path':path,'source':self._store.sources.get(path),'hash':self._store.source_hashes.get(path)}
        if action=='search':return self._store.search(p['query'],start=p.get('start',0),limit=p.get('limit',1000))
        if action=='hotspots':return self._store.hotspots(p['path'])
        if action=='insights':
            from .trace_insights import project
            return project(self._store,p['path'])
        if action=='select':
            index=p['index'];current=self._store.event(index);frame_id=current['frame_id'];headers=[];selected=None
            requested=p.get('frame_id',frame_id)
            while frame_id is not None:
                frame=self._store.frames[frame_id-1];position=bisect_right(frame.indices,index)-1
                row=self._store.row(frame.indices[position]);headers.append(row)
                if frame_id==requested:selected=self._store.event(row['index'])
                frame_id=frame.parent
            if selected is None:raise ValueError('Кадр не принадлежит выбранному шагу.')
            return {'index':index,'event':selected,'stack':headers}
        raise ValueError('Unsupported trace command')

    def _consume(self):
        changed=False
        for event in self._manager.drain():
            message=event.message
            if message['request_id']!=self._job:continue
            status=message.get('status');payload=message.get('payload',{})
            if status=='partial' and not self._discard and self._store is not None:
                try:
                    if 'metadata' in payload:
                        metadata=payload['metadata'];expected=self._context
                        if metadata['path']!=expected['path'] or metadata['source_hash']!=expected['source_hash']:raise TraceFormatError('Source provenance mismatch')
                    if 'source' in payload:self._source(payload['source'])
                    for raw in payload.get('events',[]):
                        if not self._store.append(raw):self._manager.cancel(self._job);break
                    changed=True
                except (ValueError,TypeError,KeyError):
                    self._store.mark_partial('invalid_event');self._manager.cancel(self._job)
            elif status in ('completed','failed','cancelled'):
                if self._buffer is not None:self._buffer.close();self._buffer=None
                self._job=None
                if self._source_pending:self._source_pending.clear();self._source_warning=True
                if self._discard or self._store is None:self._publish_state('empty');continue
                try:self._store.finish(payload if status=='completed' else None,terminal=status)
                except ValueError:
                    self._store.mark_partial('invalid_summary');self._store.finish(terminal='failed');status='failed'
                final='completed' if status=='completed' and payload.get('program_status')=='completed' else 'error' if status in ('completed','failed') else 'cancelled'
                self._publish_state(final,summary=dict(self._store.summary or {}),stdout=event.stdout,stderr=event.stderr,
                    error=message.get('error'),output_truncated=event.output_truncated);changed=False
        if changed:self._publish_state('recording')

    def stats(self):
        with self._condition:
            return {'thread':self._thread is not None,'pending':len(self._pending),'closed':self._closed,
                    'worker':self._manager.stats()}

    def close(self):
        with self._condition:
            if self._closed:return
            self._closed=True;self._condition.notify_all();thread=self._thread
        self._manager.close()
        if thread is not None:thread.join(timeout=5)
        if thread is not None and thread.is_alive():raise TimeoutError('Trace consumer did not close')
        if self._buffer is not None:self._buffer.close();self._buffer=None
        self._reset();self._queue.clear();self._responses.clear();self._pending.clear();self._state=None;self.notify=None
