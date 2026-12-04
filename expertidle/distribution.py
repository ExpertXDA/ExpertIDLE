"""Local, explicit update packages with atomic activation and one-step rollback.
Checksums detect damaged packages; they are NOT publisher signatures.
No network polling, remote execution or automatic installation occurs here.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from .storage import atomic_write

PRODUCT='ExpertIDLE'
MAX_BYTES=300*1024*1024
MAX_FILES=10000
MANIFEST='release.json'
MARKER='.expertidle-install.json'


def safe_relative(name: str) -> PurePosixPath:
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or '\x00' in name:
        raise ValueError('Недопустимый путь в пакете')
    path=PurePosixPath(name)
    if path.is_absolute() or any(p in ('..','.') or p.endswith((' ','.')) for p in path.parts) or str(path)!=name:
        raise ValueError('Небезопасный путь: '+name)
    reserved={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    if any(p.split('.')[0].upper() in reserved for p in path.parts):raise ValueError('Зарезервированное имя Windows')
    return path


def read_manifest(raw: bytes) -> dict:
    if len(raw)>4*1024*1024:raise ValueError('Слишком большой манифест')
    info=json.loads(raw)
    if info.get('schema')!=1 or info.get('product')!=PRODUCT:raise ValueError('Это не пакет ExpertIDLE')
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-zA-Z0-9.]+)?',str(info.get('version',''))):raise ValueError('Некорректная версия')
    files=info.get('files')
    if not isinstance(files,dict) or not 1<=len(files)<=MAX_FILES:raise ValueError('Некорректный список файлов')
    seen=set()
    for name,checksum in files.items():
        safe_relative(name)
        if name.casefold() in seen or name==MANIFEST:raise ValueError('Повторяющееся имя файла')
        seen.add(name.casefold())
        if not isinstance(checksum,str) or not re.fullmatch('[a-f0-9]{64}',checksum):raise ValueError('Некорректная контрольная сумма')
    for name in ('run.py','expertidle/__init__.py','requirements.txt','requirements-py315.txt','windows/launch.pyw','windows/setup.ps1'):
        if name not in files:raise ValueError('Неполный пакет: '+name)
    return info


def _stream_sha256(stream):
    h=hashlib.sha256()
    for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def sha256(path):
    with Path(path).open('rb') as stream:return _stream_sha256(stream)


def stage_archive(archive: Path) -> tuple[Path,str]:
    """Copy an approval candidate away from its mutable source pathname."""
    directory=Path(tempfile.mkdtemp(prefix='ExpertIDLE-approved-update-'))
    staged=directory/'package.eidupdate';digest=hashlib.sha256()
    try:
        with Path(archive).open('rb') as source,staged.open('xb') as target:
            for block in iter(lambda:source.read(1024*1024),b''):
                target.write(block);digest.update(block)
        return staged,digest.hexdigest()
    except BaseException:
        shutil.rmtree(directory,ignore_errors=True);raise


def discard_staged_archive(archive: Path) -> None:
    """Remove one staged package and its directory only when it is empty."""
    archive=Path(archive);archive.unlink(missing_ok=True)
    try:archive.parent.rmdir()
    except OSError:pass


def verify_directory(directory: Path) -> dict:
    directory=Path(directory).resolve();info=read_manifest((directory/MANIFEST).read_bytes());total=0
    for name,expected in info['files'].items():
        path=directory/name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory):raise ValueError('Отсутствует или небезопасен файл: '+name)
        total+=path.stat().st_size
        if total>MAX_BYTES:raise ValueError('Пакет слишком большой')
        if sha256(path)!=expected:raise ValueError('Повреждён файл: '+name)
    return info


def _verify_archive_identity(stream,expected_sha256: str | None) -> None:
    if expected_sha256 is None:return
    if not isinstance(expected_sha256,str) or not re.fullmatch('[a-f0-9]{64}',expected_sha256):
        raise ValueError('Некорректная контрольная сумма пакета')
    actual=_stream_sha256(stream)
    if not hmac.compare_digest(actual,expected_sha256):raise ValueError('Пакет изменён после подтверждения')
    stream.seek(0)


def _inspect_open_archive(z: zipfile.ZipFile) -> dict:
    entries=z.infolist()
    if len(entries)>MAX_FILES+1:raise ValueError('Слишком много файлов')
    names=set();total=0
    for entry in entries:
        safe_relative(entry.filename)
        if entry.is_dir() or stat.S_ISLNK(entry.external_attr>>16) or entry.flag_bits&1:raise ValueError('Недопустимая запись ZIP')
        if entry.filename.casefold() in names:raise ValueError('Повторяющееся имя файла в ZIP')
        names.add(entry.filename.casefold());total+=entry.file_size
        if total>MAX_BYTES:raise ValueError('Распакованный пакет слишком большой')
    if MANIFEST not in z.namelist():raise ValueError('Нет release.json. Нужен пакет .eidupdate, а не произвольный ZIP.')
    if z.getinfo(MANIFEST).file_size>4*1024*1024:raise ValueError('Слишком большой манифест')
    info=read_manifest(z.read(MANIFEST))
    if set(z.namelist())!=set(info['files'])|{MANIFEST}:raise ValueError('Состав ZIP не совпадает с манифестом')
    for name,expected in info['files'].items():
        h=hashlib.sha256()
        with z.open(name) as f:
            for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
        if h.hexdigest()!=expected:raise ValueError('Контрольная сумма не совпала: '+name)
    return info


def inspect_archive(archive: Path,*,expected_sha256: str | None=None) -> dict:
    with Path(archive).open('rb') as stream:
        _verify_archive_identity(stream,expected_sha256)
        with zipfile.ZipFile(stream) as z:return _inspect_open_archive(z)


def extract_archive(archive: Path,destination: Path,*,expected_sha256: str | None=None) -> dict:
    with Path(archive).open('rb') as stream:
        _verify_archive_identity(stream,expected_sha256)
        with zipfile.ZipFile(stream) as z:
            info=_inspect_open_archive(z);destination=Path(destination)
            destination.mkdir(parents=True,exist_ok=True)
            if any(destination.iterdir()):raise ValueError('Папка распаковки должна быть пустой')
            for name in [*info['files'],MANIFEST]:
                target=destination/name;target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(name) as src,target.open('xb') as out:shutil.copyfileobj(src,out)
    verify_directory(destination)
    return info


def ensure_install_root(root: Path) -> Path:
    root=Path(root).resolve()
    if root.exists() and any(root.iterdir()) and not (root/MARKER).is_file():raise ValueError('Папка уже занята. Установка в неё запрещена: '+str(root))
    root.mkdir(parents=True,exist_ok=True)
    if (root/MARKER).exists():
        if json.loads((root/MARKER).read_text()).get('product')!=PRODUCT:raise ValueError('Неверный маркер установки')
    else:atomic_write(root/MARKER,json.dumps({'product':PRODUCT,'schema':1,'id':uuid.uuid4().hex}).encode())
    return root


def stage_release(source: Path,root: Path) -> tuple[dict,Path]:
    info=verify_directory(source);root=ensure_install_root(root);versions=root/'versions';versions.mkdir(exist_ok=True)
    target=versions/info['version']
    if target.exists():
        old=verify_directory(target)
        if old['files']!=info['files']:raise ValueError('Нельзя заменить другой сборкой тот же номер версии')
        return info,target
    stage=Path(tempfile.mkdtemp(prefix='.stage-',dir=versions))
    try:
        for name in [*info['files'],MANIFEST]:
            dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/name,dest)
        verify_directory(stage);os.replace(stage,target)
    finally:
        if stage.exists():shutil.rmtree(stage)
    return info,target


def load_state(root: Path) -> dict | None:
    path=Path(root)/'current.json'
    if not path.exists():return None
    data=json.loads(path.read_text(encoding='utf-8'))
    if data.get('product')!=PRODUCT:raise ValueError('Неверный файл состояния')
    return data


def _check_entry(root: Path,entry: dict):
    for key,prefix in [('release','versions'),('runtime','runtimes')]:
        path=safe_relative(entry[key])
        if path.parts[0]!=prefix or len(path.parts)!=2:raise ValueError('Неверный путь '+key)
        target=(root/str(path)).resolve()
        if not target.is_relative_to(root.resolve()) or not target.is_dir():raise ValueError('Не найдена папка '+key)
    manifest=verify_directory(root/entry['release'])
    if manifest['version']!=entry['version']:raise ValueError('Версия не совпадает с манифестом')


def activate(root: Path,entry: dict) -> dict:
    root=ensure_install_root(root);_check_entry(root,entry);old=load_state(root)
    current={**entry,'product':PRODUCT,'schema':1}
    if old and old.get('release')!=entry['release']:
        current['previous']={k:v for k,v in old.items() if k!='previous'}
    elif old and old.get('previous'):current['previous']=old['previous']
    atomic_write(root/'current.json',json.dumps(current,ensure_ascii=False,indent=2).encode('utf-8'));return current


def rollback(root: Path) -> dict:
    root=ensure_install_root(root);state=load_state(root)
    if not state or not state.get('previous'):raise ValueError('Предыдущей версии нет')
    return activate(root,state['previous'])
