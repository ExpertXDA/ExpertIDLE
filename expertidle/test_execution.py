"""Structured unittest/pytest discovery and execution inside an owned worker."""
from __future__ import annotations

import inspect
from pathlib import Path
import time
import traceback
import unittest


STATUSES=('not_run','running','passed','failed','error','skipped','xfail','xpass','cancelled','timeout')


def _payload(message):
    payload=message['payload'];allowed={'root','framework','ids'}
    if type(payload) is not dict or set(payload)-allowed:raise ValueError('Invalid test request')
    root=Path(payload.get('root','')).resolve(strict=True)
    if not root.is_dir():raise ValueError('Invalid test root')
    framework=payload.get('framework','unittest')
    if framework not in ('unittest','pytest'):raise ValueError('Invalid test framework')
    ids=payload.get('ids',[])
    if type(ids) is not list or len(ids)>10000 or any(type(x) is not str or not 1<=len(x)<=4096 for x in ids):raise ValueError('Invalid test IDs')
    return root,framework,ids


def _relative(root,path):
    try:return Path(path).resolve().relative_to(root).as_posix()
    except (OSError,ValueError,RuntimeError):return None


def _flatten(suite):
    for test in suite:
        if isinstance(test,unittest.TestSuite):yield from _flatten(test)
        else:yield test


def _unittest_record(root,test):
    identity=test.id()[:4096];path=None;line=0
    try:
        method=type(test).__dict__.get(getattr(test,'_testMethodName',''))
        code=getattr(method,'__code__',None)
        if code is not None:path=_relative(root,code.co_filename);line=code.co_firstlineno
        if path is None:
            path=_relative(root,inspect.getsourcefile(type(test)) or '')
    except (OSError,TypeError):pass
    return {'test_id':identity,'framework':'unittest','source_path':path,'line':line,'status':'not_run'}


def _exception(root,err):
    kind=type.__dict__['__name__'].__get__(err[0],type)[:128];frames=[]
    for frame in traceback.extract_tb(err[2])[-32:]:
        path=_relative(root,frame.filename)
        if path is not None:frames.append({'path':path,'line':frame.lineno,'function':frame.name[:256]})
    message=kind
    value=err[1]
    if type(value) in (AssertionError,RuntimeError,ValueError,TypeError,KeyError,ImportError,ModuleNotFoundError):
        args=BaseException.args.__get__(value,type(value))
        safe=[str(x) for x in args[:3] if type(x) in (str,int,float,bool,type(None))]
        if safe:message+=': '+', '.join(safe)[:1000]
    text='\n'.join('  '+frame['path']+':'+str(frame['line'])+' · '+frame['function'] for frame in frames)
    return message,(message+'\n'+text)[:64*1024],frames


class _Result(unittest.TestResult):
    def __init__(self,root,channel):super().__init__();self.root=root;self.channel=channel;self.started={}
    def startTest(self,test):self.started[id(test)]=time.perf_counter();super().startTest(test)
    def _send(self,test,status,err=None,reason=''):
        row=_unittest_record(self.root,test);row.update(status=status,duration=max(0.,time.perf_counter()-self.started.pop(id(test),time.perf_counter())))
        if err is not None:
            row['message'],row['traceback'],row['frames']=_exception(self.root,err)
            if row['source_path'] is None and row['frames']:row['source_path']=row['frames'][-1]['path'];row['line']=row['frames'][-1]['line']
        elif reason:row['message']=str(reason)[:1000]
        self.channel.send('partial',{'result':row})
    def addSuccess(self,test):self._send(test,'passed')
    def addFailure(self,test,err):self.failures.append((test,''));self._send(test,'failed',err)
    def addError(self,test,err):self.errors.append((test,''));self._send(test,'error',err)
    def addSkip(self,test,reason):self.skipped.append((test,str(reason)[:1000]));self._send(test,'skipped',reason=reason)
    def addExpectedFailure(self,test,err):self.expectedFailures.append((test,''));self._send(test,'xfail',err)
    def addUnexpectedSuccess(self,test):self.unexpectedSuccesses.append(test);self._send(test,'xpass')


def _unittest(root,ids,channel,run):
    loader=unittest.TestLoader();suite=loader.discover(str(root),pattern='test*.py',top_level_dir=str(root));tests=list(_flatten(suite))
    records=[_unittest_record(root,test) for test in tests]
    if not run:
        for test,record in zip(tests,records):
            if type.__dict__['__name__'].__get__(type(test),type)=='_FailedTest':
                exception=vars(test).get('_exception');kind=type.__dict__['__name__'].__get__(type(exception),type) if exception is not None else 'ImportError'
                record.update(status='error',message='Collection error: '+kind[:128])
                channel.send('partial',{'collection_error':record['test_id']+' · '+record['message']})
        for start in range(0,len(records),64):channel.send('partial',{'tests':records[start:start+64],'framework':'unittest'})
        return {'framework':'unittest','count':len(records),'available':True}
    selected=set(ids);chosen=[test for test in tests if not selected or test.id() in selected]
    result=_Result(root,channel);unittest.TestSuite(chosen).run(result)
    return {'framework':'unittest','count':len(chosen),'available':True,'successful':result.wasSuccessful()}


class _PytestPlugin:
    def __init__(self,root,channel,run):self.root=root;self.channel=channel;self.run=run;self.count=0
    def pytest_collection_finish(self,session):
        self.count=len(session.items)
        if self.run:return
        batch=[]
        for item in session.items:
            path,line,_=item.location;batch.append({'test_id':item.nodeid[:4096],'framework':'pytest','source_path':_relative(self.root,path),'line':line+1,'status':'not_run'})
            if len(batch)>=64:self.channel.send('partial',{'tests':batch,'framework':'pytest'});batch=[]
        if batch:self.channel.send('partial',{'tests':batch,'framework':'pytest'})
    def pytest_collectreport(self,report):
        if report.failed:self.channel.send('partial',{'collection_error':str(report.longrepr)[:64*1024]})
    def pytest_runtest_logreport(self,report):
        if not self.run:return
        if report.when=='setup' and report.passed:return
        if report.when=='teardown' and report.passed:return
        if report.when=='call':
            if hasattr(report,'wasxfail'):status='xpass' if report.passed else 'xfail'
            else:status={'passed':'passed','failed':'failed','skipped':'skipped'}[report.outcome]
        else:status='skipped' if report.skipped else 'error'
        path,line,_=report.location;row={'test_id':report.nodeid[:4096],'framework':'pytest','source_path':_relative(self.root,path),'line':line+1,
            'status':status,'duration':max(0.,float(report.duration))}
        if not report.passed:row.update(message=str(report.longrepr)[:1000],traceback=report.longreprtext[:64*1024])
        self.channel.send('partial',{'result':row})


def _pytest(root,ids,channel,run):
    try:import pytest
    except ImportError:return {'framework':'pytest','count':0,'available':False}
    plugin=_PytestPlugin(root,channel,run);args=['-q','--disable-warnings','--tb=short']
    if not run:args.append('--collect-only')
    args.extend(ids or [str(root)]);code=pytest.main(args,plugins=[plugin])
    return {'framework':'pytest','count':plugin.count,'available':True,'exit_code':int(code),'successful':int(code) in ((0,5) if not run else (0,))}


def dispatch(message,channel):
    root,framework,ids=_payload(message);run=message['kind']=='tests.run'
    return (_unittest if framework=='unittest' else _pytest)(root,ids,channel,run)
