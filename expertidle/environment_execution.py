"""Explicit bounded environment operations executed in an owned worker."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import uuid


def _redact(text):
    text=re.sub(r'(https?://)[^/\s@]+@',r'\1<redacted>@',text,flags=re.I)
    text=re.sub(r'(?i)(authorization\s*:\s*bearer\s+)[^\s]+',r'\1<redacted>',text)
    return re.sub(r'(?i)(token|password|passwd|key)=([^\s&]+)',r'\1=<redacted>',text)


def _root(payload):
    root=Path(payload.get('root','')).resolve(strict=True)
    if not root.is_dir():raise ValueError('Invalid environment project root')
    return root


def _inside(root,path):
    candidate=Path(path)
    if not candidate.is_absolute():candidate=root/candidate
    cursor=candidate
    while cursor!=root and cursor.parent!=cursor:
        if cursor.exists() and (cursor.is_symlink() or getattr(cursor,'is_junction',lambda:False)()):raise ValueError('Environment path cannot use a link or junction')
        cursor=cursor.parent
    resolved=candidate.resolve()
    if resolved==root or not resolved.is_relative_to(root):raise ValueError('Environment path must be inside the project')
    return resolved


def _python(path):return Path(path)/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def _probe(path):
    try:
        result=subprocess.run([str(path),'-I','-X','utf8','-c','import json,platform,sys;print(json.dumps({"executable":sys.executable,"version":platform.python_version(),"architecture":platform.architecture()[0]}))'],
            stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=5,check=False)
        if result.returncode:return None
        data=json.loads(result.stdout[-8192:]);executable=Path(data['executable']).resolve()
        return {'path':str(executable),'version':str(data['version'])[:64],'architecture':str(data['architecture'])[:32],'available':True}
    except (OSError,ValueError,subprocess.SubprocessError,json.JSONDecodeError):return None


def discover(payload):
    root=_root(payload);candidates=payload.get('candidates',[])
    if type(candidates) is not list or len(candidates)>32 or any(type(x) is not str or len(x)>4096 for x in candidates):raise ValueError('Invalid Python candidates')
    paths=[sys.executable,getattr(sys,'_base_executable',sys.executable),*candidates]
    for name in ('python','python3'):
        found=shutil.which(name)
        if found:paths.append(found)
    if os.name=='nt':
        launcher=shutil.which('py')
        if launcher:
            try:
                listing=subprocess.run([launcher,'-0p'],stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=5,check=False).stdout
                for line in listing.splitlines():
                    match=re.search(r'([A-Za-z]:\\.*?python(?:w)?\.exe)\s*$',line,re.I)
                    if match:paths.append(match.group(1))
            except (OSError,subprocess.SubprocessError):pass
    for folder in (root/'.venv',root/'venv'):
        executable=_python(folder)
        if executable.is_file():paths.append(str(executable))
    result=[];seen=set()
    for path in paths[:64]:
        try:key=os.path.normcase(str(Path(path).resolve()))
        except OSError:continue
        if key in seen:continue
        seen.add(key);item=_probe(path)
        if item is not None:result.append(item)
    return {'interpreters':result}


def venvs(payload):
    root=_root(payload);folders=[root/'.venv',root/'venv'];container=root/'.envs'
    if container.is_dir() and not container.is_symlink():folders.extend(list(container.iterdir())[:64])
    result=[]
    for folder in folders:
        try:
            if not folder.is_dir():continue
            incomplete=(folder/'.expertidle-incomplete').is_file();python=_python(folder)
            if not incomplete and not (folder/'pyvenv.cfg').is_file():continue
            result.append({'path':str(folder.resolve()),'python':str(python.resolve()) if python.exists() else None,'incomplete':incomplete,'available':python.is_file()})
        except OSError:continue
    return {'environments':result}


def create(payload):
    root=_root(payload);target=_inside(root,payload.get('target',''))
    if target.exists():raise ValueError('Environment target already exists')
    target.parent.mkdir(parents=True,exist_ok=True)
    # The target itself carries a marker until success. If the owned process is
    # force-cancelled, the incomplete environment remains visible/recoverable
    # instead of leaking an invisible staging directory.
    stage=target
    stage.mkdir();marker=stage/'.expertidle-incomplete';marker.write_text(str(target),encoding='utf-8')
    try:
        command=[sys.executable,'-I','-m','venv',str(stage)]
        if payload.get('without_pip'):command.append('--without-pip')
        result=subprocess.run(command,stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=600,check=False)
        if result.returncode:raise RuntimeError(_redact(('venv failed\n'+result.stdout+'\n'+result.stderr)[-128*1024:]))
        marker.unlink(missing_ok=True)
        executable=_python(target)
        if not executable.is_file():raise RuntimeError('Created environment has no Python executable')
        return {'path':str(target),'python':str(executable),'probe':_probe(executable),'output':_redact((result.stdout+result.stderr)[-128*1024:])}
    except BaseException:
        if stage.exists():shutil.rmtree(stage,ignore_errors=True)
        raise


def pip_list(payload):
    _root(payload)
    result=subprocess.run([sys.executable,'-I','-m','pip','list','--format=json','--disable-pip-version-check'],stdin=subprocess.DEVNULL,capture_output=True,timeout=120,check=False)
    if result.returncode:raise RuntimeError(_redact('pip list failed: '+result.stderr.decode('utf-8','replace')[-4000:]))
    if len(result.stdout)>2*1024*1024:raise ValueError('pip list result is too large')
    data=json.loads(result.stdout.decode('utf-8'))
    packages=[]
    for item in data[:5000]:
        if type(item) is dict and type(item.get('name')) is str and type(item.get('version')) is str:packages.append({'name':item['name'][:256],'version':item['version'][:256]})
    return {'packages':packages}


def requirements(payload):
    root=_root(payload);files=[]
    for name in ('requirements.txt','pyproject.toml'):
        path=root/name
        if path.is_file() and not path.is_symlink():
            raw=path.read_bytes()
            if len(raw)<=1024*1024:files.append({'path':name,'text':raw.decode('utf-8','replace')})
    return {'files':files}


def pip_action(payload):
    root=_root(payload);action=payload.get('action');argument=payload.get('argument','')
    if type(argument) is not str or not 1<=len(argument)<=4096:raise ValueError('Invalid pip argument')
    command=[sys.executable,'-I','-m','pip','--disable-pip-version-check']
    if action in ('install','upgrade'):
        path=Path(argument)
        if path.suffix.lower()=='.whl':
            path=path.resolve(strict=True)
            if not path.is_file():raise ValueError('Wheel is unavailable')
            argument=str(path)
        elif re.fullmatch(r'[A-Za-z0-9_.-]+(?:==[A-Za-z0-9_.+!-]+)?',argument) is None:raise ValueError('Invalid package name')
        command+=['install']+(['--upgrade'] if action=='upgrade' else [])+[argument]
    elif action=='uninstall':
        if re.fullmatch(r'[A-Za-z0-9_.-]+',argument) is None:raise ValueError('Invalid package name')
        command+=['uninstall','-y',argument]
    elif action=='requirements':
        path=_inside(root,argument)
        if not path.is_file() or path.name!='requirements.txt':raise ValueError('Invalid requirements file')
        command+=['install','-r',str(path)]
    else:raise ValueError('Invalid pip action')
    result=subprocess.run(command,stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800,check=False)
    output=_redact((result.stdout+'\n'+result.stderr)[-128*1024:])
    return {'ok':result.returncode==0,'returncode':result.returncode,'output':output,'partial_possible':result.returncode!=0}


def delete(payload):
    root=_root(payload);target=_inside(root,payload.get('target',''))
    if not target.exists() or target.is_symlink() or getattr(target,'is_junction',lambda:False)():raise ValueError('Unsafe environment target')
    if not ((target/'pyvenv.cfg').is_file() or (target/'.expertidle-incomplete').is_file()):raise ValueError('Selected folder is not a managed environment')
    protected=payload.get('protected')
    if type(protected) is not str or not protected:raise ValueError('Current project interpreter is required')
    try:
        if (Path(sys.executable).resolve().is_relative_to(target)
                or Path(protected).resolve().is_relative_to(target)):raise ValueError('Cannot delete the active environment')
    except OSError:raise ValueError('Cannot validate the running interpreter') from None
    trash=target.parent/('.expertidle-delete-'+target.name+'-'+uuid.uuid4().hex);os.replace(target,trash)
    shutil.rmtree(trash);return {'deleted':str(target)}


def dispatch(message,channel):
    payload=message['payload'];kind=message['kind']
    if type(payload) is not dict:raise ValueError('Invalid environment payload')
    return {'env.discover':discover,'env.venvs':venvs,'env.create':create,'env.pip_list':pip_list,
            'env.requirements':requirements,'env.pip':pip_action,'env.delete':delete}[kind](payload)
