"""Lazy owned-worker service for environment operations."""
from __future__ import annotations

from pathlib import Path
import uuid

from .worker_manager import WorkerManager,WorkerLimits


class EnvironmentBusy(RuntimeError):pass


class EnvironmentService:
    def __init__(self,notify=None):
        self.manager=WorkerManager(limits=WorkerLimits(max_workers=1,max_tasks=1,max_results=4,max_partial_results=4,timeout_seconds=600),notify=notify)
        self.notify=notify;self.job=None;self.operation=None;self.run_id=None;self.document_id=uuid.uuid4().hex;self.closed=False
    def start(self,operation,*,root,interpreter,payload=None,timeout=600):
        if self.closed:raise RuntimeError('Environment service is closed')
        if self.job is not None:raise EnvironmentBusy('Операция окружения уже выполняется.')
        root=Path(root).resolve(strict=True);data={'root':str(root),**dict(payload or {})};self.run_id=uuid.uuid4().hex;self.operation=operation
        self.job=self.manager.submit('env.'+operation,data,interpreter=interpreter,project_id=str(root),document_id=self.document_id,
            run_id=self.run_id,cwd=str(root),timeout=timeout)
        return self.run_id
    def cancel(self):return self.manager.cancel(self.job) if self.job is not None else False
    def drain(self):
        events=self.manager.drain()
        for event in events:
            if event.message['request_id']==self.job and event.message.get('status') in ('completed','failed','cancelled'):self.job=None
        return events
    def stats(self):return {'busy':self.job is not None,**self.manager.stats()}
    def close(self):
        if self.closed:return
        self.closed=True;self.manager.close();self.job=None;self.notify=None
