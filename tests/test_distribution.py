"""Real filesystem/ZIP regression tests; Windows integration remains a separate gate."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from expertidle.distribution import (
    MAX_ARCHIVE_BYTES, MAX_DIRECTORY_BYTES, MAX_FILES, activate, discard_staged_archive,
    ensure_install_root, extract_archive, inspect_archive, load_state, read_manifest,
    rollback, safe_relative, sha256, stage_archive, stage_release, verify_directory,
)
from expertidle.runtime import requirements_name,supports_version,console_python
ROOT=Path(__file__).resolve().parents[1]


def package(root,version='0.3.0-qt.2',extra=None):
    root.mkdir(parents=True,exist_ok=True)
    names=['run.py','expertidle/__init__.py','requirements.txt','requirements-py315.txt','windows/launch.pyw','windows/setup.ps1']
    data={name:(version+'\n# '+name).encode() for name in names}
    if extra:data.update(extra)
    for name,raw in data.items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    manifest={'schema':1,'product':'ExpertIDLE','version':version,'files':{name:hashlib.sha256(raw).hexdigest() for name,raw in data.items()}}
    (root/'release.json').write_text(json.dumps(manifest),encoding='utf-8');return manifest


def archive(src,path):
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        for p in src.rglob('*'):
            if p.is_file():z.write(p,p.relative_to(src).as_posix())
    return path

class DistributionTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_valid_manifest(self):
        info=package(self.root/'src');self.assertEqual(verify_directory(self.root/'src'),info)
    def test_modified_file_rejected(self):
        package(self.root/'src');(self.root/'src/run.py').write_text('tampered')
        with self.assertRaises(ValueError):verify_directory(self.root/'src')
    def test_missing_file_rejected(self):
        package(self.root/'src');(self.root/'src/run.py').unlink()
        with self.assertRaises(ValueError):verify_directory(self.root/'src')
    def test_path_traversal_rejected(self):
        for name in ('../a','a/../b','/a','C:/a','a\\b','a//b','a/./b','a:stream','a.','a /b','CON','a/NUL.txt'):
            with self.subTest(name=name),self.assertRaises(ValueError):safe_relative(name)
    def test_zip_roundtrip(self):
        info=package(self.root/'src',extra={'assets/тест.txt':'данные'.encode()});z=archive(self.root/'src',self.root/'update.eidupdate')
        self.assertEqual(inspect_archive(z),info);extract_archive(z,self.root/'out');self.assertEqual(verify_directory(self.root/'out'),info)
    def test_staged_archive_keeps_approved_bytes(self):
        approved=package(self.root/'approved');selected=archive(self.root/'approved',self.root/'selected.eidupdate')
        staged,digest=stage_archive(selected)
        try:
            self.assertEqual(inspect_archive(staged,expected_sha256=digest),approved)
            package(self.root/'replacement','9.9.9');replacement=archive(self.root/'replacement',self.root/'replacement.eidupdate')
            shutil.copyfile(replacement,selected)
            self.assertEqual(inspect_archive(staged,expected_sha256=digest),approved)
        finally:discard_staged_archive(staged)
        self.assertFalse(staged.exists());self.assertFalse(staged.parent.exists())
    def test_replacement_digest_rejected_before_extraction(self):
        package(self.root/'approved');selected=archive(self.root/'approved',self.root/'selected.eidupdate');digest=sha256(selected)
        package(self.root/'replacement','9.9.9');replacement=archive(self.root/'replacement',self.root/'replacement.eidupdate')
        shutil.copyfile(replacement,selected)
        with self.assertRaisesRegex(ValueError,'после подтверждения'):extract_archive(selected,self.root/'out',expected_sha256=digest)
        self.assertFalse((self.root/'out').exists())
    def test_malformed_archive_digest_rejected(self):
        package(self.root/'src');selected=archive(self.root/'src',self.root/'selected.eidupdate')
        with self.assertRaisesRegex(ValueError,'Некорректная контрольная сумма'):inspect_archive(selected,expected_sha256='A'*64)
    def test_zip_directory_limits_run_before_zipfile(self):
        eocd=lambda count,size,offset=0:struct.pack('<4s4H2IH',b'PK\x05\x06',0,0,count,count,size,offset,0)
        central=struct.pack('<4s24x4H10x',b'PK\x01\x02',0,0,0,0)
        cases={
            'too-many':eocd(MAX_FILES+2,0),
            'oversized-directory':eocd(1,MAX_DIRECTORY_BYTES+1),
            'zip64':struct.pack('<4s4H2IH',b'PK\x05\x06',0,0,0xffff,0xffff,0xffffffff,0xffffffff,0),
            'hidden-record':central*2+eocd(1,len(central)*2),
        }
        for name,raw in cases.items():
            path=self.root/(name+'.eidupdate');path.write_bytes(raw)
            with self.subTest(name=name),patch('expertidle.distribution.zipfile.ZipFile') as parser:
                with self.assertRaises(ValueError):inspect_archive(path)
                parser.assert_not_called()
    def test_zip_file_size_limit_runs_before_zipfile(self):
        path=self.root/'oversized.eidupdate';path.write_bytes(b'not a ZIP')
        with patch('expertidle.distribution.os.fstat') as metadata,patch('expertidle.distribution.zipfile.ZipFile') as parser:
            metadata.return_value.st_size=MAX_ARCHIVE_BYTES+1
            with self.assertRaises(ValueError):inspect_archive(path)
            parser.assert_not_called()
    def test_zip_unlisted_file_rejected(self):
        package(self.root/'src');z=archive(self.root/'src',self.root/'bad.eidupdate')
        with zipfile.ZipFile(z,'a') as f:f.writestr('extra.py','x')
        with self.assertRaises(ValueError):inspect_archive(z)
    def test_zip_traversal_does_not_escape(self):
        z=self.root/'bad.zip'
        with zipfile.ZipFile(z,'w') as f:f.writestr('../escaped.txt','bad')
        with self.assertRaises(ValueError):extract_archive(z,self.root/'out')
        self.assertFalse((self.root/'escaped.txt').exists())
    def test_zip_case_collision_rejected(self):
        package(self.root/'src');z=archive(self.root/'src',self.root/'bad.zip')
        with zipfile.ZipFile(z,'a') as f:f.writestr('RUN.PY','bad')
        with self.assertRaises(ValueError):inspect_archive(z)
    def test_zip_symlink_rejected(self):
        package(self.root/'src');z=archive(self.root/'src',self.root/'bad.zip')
        with zipfile.ZipFile(z,'a') as f:
            info=zipfile.ZipInfo('link');info.external_attr=(0o120777<<16);f.writestr(info,'run.py')
        with self.assertRaises(ValueError):inspect_archive(z)
    def test_unknown_destination_preserved(self):
        root=self.root/'owned';root.mkdir();(root/'keep').write_text('user')
        with self.assertRaises(ValueError):ensure_install_root(root)
        self.assertEqual((root/'keep').read_text(),'user')
    def test_stage_does_not_activate(self):
        package(self.root/'src');info,path=stage_release(self.root/'src',self.root/'installed');self.assertTrue(path.is_dir());self.assertIsNone(load_state(self.root/'installed'))
    def test_stage_identical_is_idempotent(self):
        package(self.root/'src');a=stage_release(self.root/'src',self.root/'installed');b=stage_release(self.root/'src',self.root/'installed');self.assertEqual(a,b)
    def test_same_version_different_payload_rejected(self):
        package(self.root/'src');stage_release(self.root/'src',self.root/'installed');package(self.root/'other',extra={'new.py':b'new'})
        with self.assertRaises(ValueError):stage_release(self.root/'other',self.root/'installed')
    def entry(self,version='0.3.0-qt.2'):
        src=self.root/version;package(src,version);_,release=stage_release(src,self.root/'installed')
        runtime=self.root/'installed/runtimes/test';runtime.mkdir(parents=True,exist_ok=True)
        return {'version':version,'release':release.relative_to(self.root/'installed').as_posix(),'runtime':'runtimes/test','base_python':sys.executable}
    def test_activate_and_rollback(self):
        a=self.entry();b=self.entry('0.3.0-qt.3');dest=self.root/'installed'
        activate(dest,a);activate(dest,b);self.assertEqual(load_state(dest)['version'],'0.3.0-qt.3');rollback(dest);self.assertEqual(load_state(dest)['version'],'0.3.0-qt.2')
    def test_rollback_missing(self):
        a=self.entry();dest=self.root/'installed';activate(dest,a)
        with self.assertRaises(ValueError):rollback(dest)
    def test_invalid_activation_keeps_current(self):
        a=self.entry();dest=self.root/'installed';activate(dest,a)
        with self.assertRaises(ValueError):activate(dest,{**a,'runtime':'../outside'})
        self.assertEqual(load_state(dest)['version'],a['version'])
    def test_config_never_written_by_update(self):
        profile=self.root/'profile';profile.mkdir();sentinel=profile/'settings.json';sentinel.write_text('{"user":true}');buffer=profile/'unsaved.py';buffer.write_text('unsaved = 42')
        a=self.entry();b=self.entry('0.3.0-qt.3');activate(self.root/'installed',a);activate(self.root/'installed',b);rollback(self.root/'installed')
        self.assertEqual(sentinel.read_text(),'{"user":true}');self.assertEqual(buffer.read_text(),'unsaved = 42')
    def test_315_uses_new_qt_dependencies(self):
        self.assertEqual(requirements_name((3,15)),'requirements-py315.txt');self.assertIn('6.12.0',(ROOT/requirements_name((3,15))).read_text());self.assertIn('1.8.22',(ROOT/'requirements-py315.txt').read_text())
    def test_313_keeps_locally_tested_dependencies(self):self.assertEqual(requirements_name((3,13)),'requirements.txt')
    def test_version_limits(self):
        self.assertTrue(supports_version((3,15)));self.assertFalse(supports_version((3,16)));self.assertFalse(supports_version((3,10)))
    def test_pythonw_protocol_worker_uses_python(self):
        (self.root/'python.exe').write_bytes(b'test');self.assertEqual(console_python(self.root/'pythonw.exe'),str(self.root/'python.exe'))
    def test_windows_exes_gui_subsystem_and_icon(self):
        for filename in ('ExpertIDLE-Setup.exe','windows/ExpertIDLE.exe'):
            raw=(ROOT/filename).read_bytes();self.assertEqual(raw[:2],b'MZ');offset=struct.unpack_from('<I',raw,0x3c)[0];self.assertEqual(raw[offset:offset+4],b'PE\0\0')
            self.assertEqual(struct.unpack_from('<H',raw,offset+24+68)[0],2)
            self.assertIn(b'.rsrc',raw)
    def test_icon_is_multisize(self):
        raw=(ROOT/'assets/ExpertIDLE.ico').read_bytes();self.assertEqual(struct.unpack_from('<HHH',raw),(0,1,9));sizes=[raw[6+16*i] or 256 for i in range(9)];self.assertEqual(sizes,[16,20,24,32,40,48,64,128,256])
    def test_current_file_write_failure_preserves_old(self):
        a=self.entry();b=self.entry('0.3.0-qt.3');dest=self.root/'installed';activate(dest,a)
        with patch('expertidle.distribution.atomic_write',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):activate(dest,b)
        self.assertEqual(load_state(dest)['version'],a['version'])

if __name__=='__main__':unittest.main()
