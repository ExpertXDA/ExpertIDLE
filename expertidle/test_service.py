"""Lazy owned subprocess service for explicit test discovery and runs."""
from __future__ import annotations

from pathlib import Path
import uuid

from .worker_manager import WorkerManager,WorkerLimits


class TestBusy(RuntimeError):pass


class TestService:
    def __init__(self,notify=None):
        self.notify=notify;self.manager=WorkerManager(limits=WorkerLimits(max_workers=1,max_tasks=1,max_results=4,max_partial_results=16,timeout_seconds=300),notify=notify)
        self.job=None;self.run_id=None;self.document_id=uuid.uuid4().hex;self.closed=False
    def start(self,action,*,root,interpreter,framework='unittest',ids=None,timeout=300):
        if self.closed:raise RuntimeError('Test service is closed')
        if self.job is not None:raise TestBusy('Сначала заверши текущую операцию тестов.')
        root=Path(root).resolve(strict=True)
        if not root.is_dir():raise ValueError('Корень тестов недоступен.')
        self.run_id=uuid.uuid4().hex
        self.job=self.manager.submit('tests.'+action,{'root':str(root),'framework':framework,'ids':list(ids or [])},
            interpreter=interpreter,project_id=str(root),document_id=self.document_id,run_id=self.run_id,cwd=str(root),timeout=timeout)
        return self.run_id
    def cancel(self):return self.manager.cancel(self.job) if self.job is not None else False
    def drain(self):
        events=self.manager.drain()
        for event in events:
            if event.message['request_id']==self.job and event.message.get('status') in ('completed','failed','cancelled'):self.job=None
        return events
    def stats(self):return {**self.manager.stats(),'active':self.job is not None}
    def close(self):
        if self.closed:return
        self.closed=True;self.manager.close();self.job=None;self.notify=None
