"""Real environment discovery, venv and offline local-wheel flow."""
from pathlib import Path
import csv
import io
import os
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

from expertidle.environment_service import EnvironmentService


class EnvironmentServiceTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory(prefix='ExpertIDLE env тест ');self.root=Path(self.temp.name);self.service=EnvironmentService();self.events=[]
    def tearDown(self):self.service.close();self.temp.cleanup()
    def command(self,operation,interpreter=sys.executable,payload=None,timeout=120):
        run=self.service.start(operation,root=self.root,interpreter=interpreter,payload=payload,timeout=timeout);end=time.monotonic()+timeout+10
        while time.monotonic()<end:
            for event in self.service.drain():
                if event.message.get('run_id')==run and event.message.get('status') in ('completed','failed','cancelled'):
                    self.assertEqual(event.message['status'],'completed',event.message);return event.message['payload']
            time.sleep(.01)
        self.fail(str(self.service.stats()))
    def wheel(self):
        path=self.root/'offline_demo-1.0-py3-none-any.whl';dist='offline_demo-1.0.dist-info'
        files={'offline_demo/__init__.py':b'VALUE=42\n',dist+'/METADATA':b'Metadata-Version: 2.1\nName: offline-demo\nVersion: 1.0\n',dist+'/WHEEL':b'Wheel-Version: 1.0\nGenerator: ExpertIDLE-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n'}
        record=''.join(name+',,\n' for name in files)+dist+'/RECORD,,\n';files[dist+'/RECORD']=record.encode()
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
            for name,data in files.items():archive.writestr(name,data)
        return path

    def test_discover_create_activate_list_offline_wheel_and_safe_delete(self):
        discovered=self.command('discover',payload={'candidates':[sys.executable]});self.assertTrue(any(Path(x['path']).samefile(sys.executable) for x in discovered['interpreters']))
        target=self.root/'.venv';created=self.command('create',payload={'target':str(target)},timeout=180);python=created['python'];self.assertTrue(Path(python).is_file())
        environments=self.command('venvs')['environments'];self.assertTrue(any(x['path']==str(target) and x['available'] for x in environments))
        wheel=self.wheel();installed=self.command('pip',interpreter=python,payload={'action':'install','argument':str(wheel)},timeout=180);self.assertTrue(installed['ok'],installed['output'])
        packages=self.command('pip_list',interpreter=python)['packages'];self.assertIn('offline-demo',{x['name'].lower() for x in packages})
        (self.root/'requirements.txt').write_text('offline-demo==1.0\n',encoding='utf-8');self.assertIn('offline-demo',self.command('requirements')['files'][0]['text'])
        run=self.service.start('delete',root=self.root,interpreter=sys.executable,payload={'target':str(target),'protected':python});end=time.monotonic()+10;terminal=None
        while time.monotonic()<end and terminal is None:terminal=next((e for e in self.service.drain() if e.message.get('run_id')==run and e.message.get('status') in ('failed','completed')),None);time.sleep(.01)
        self.assertEqual(terminal.message['status'],'failed');self.assertTrue(target.exists())
        deleted=self.command('delete',payload={'target':str(target),'protected':sys.executable});self.assertEqual(deleted['deleted'],str(target));self.assertFalse(target.exists())

    def test_delete_refuses_project_root_and_unrelated_folder(self):
        other=self.root/'data';other.mkdir()
        for target in (self.root,other):
            run=self.service.start('delete',root=self.root,interpreter=sys.executable,payload={'target':str(target),'protected':sys.executable});end=time.monotonic()+10
            terminal=None
            while time.monotonic()<end and terminal is None:
                terminal=next((e for e in self.service.drain() if e.message.get('run_id')==run and e.message.get('status') in ('failed','completed')),None);time.sleep(.01)
            self.assertIsNotNone(terminal);self.assertEqual(terminal.message['status'],'failed');self.assertTrue(other.exists())

    def test_cancelled_creation_is_absent_or_visible_as_incomplete_and_removable(self):
        target=self.root/'.venv';run=self.service.start('create',root=self.root,interpreter=sys.executable,payload={'target':str(target)},timeout=180);end=time.monotonic()+10
        marker=target/'.expertidle-incomplete'
        while time.monotonic()<end and not marker.exists():time.sleep(.005)
        self.assertTrue(marker.exists());self.assertTrue(self.service.cancel());terminal=None
        while time.monotonic()<end and terminal is None:terminal=next((e for e in self.service.drain() if e.message.get('run_id')==run and e.message.get('status') in ('cancelled','failed','completed')),None);time.sleep(.01)
        self.assertIsNotNone(terminal);self.assertEqual(terminal.message['status'],'cancelled')
        listed=self.command('venvs')['environments'];self.assertTrue(any(x['path']==str(target) and x['incomplete'] for x in listed))
        self.command('delete',payload={'target':str(target),'protected':sys.executable});self.assertFalse(target.exists())

    def test_offline_package_failure_is_honest_and_credentials_are_redacted(self):
        from expertidle.environment_execution import _redact
        raw='https://user:super-secret@example.invalid/simple?token=query-secret Authorization: Bearer header-secret password=form-secret'
        cleaned=_redact(raw)
        for secret in ('super-secret','query-secret','header-secret','form-secret'):self.assertNotIn(secret,cleaned)
        with patch.dict(os.environ,{'PIP_NO_INDEX':'1','PIP_DISABLE_PIP_VERSION_CHECK':'1'},clear=False):
            result=self.command('pip',payload={'action':'install','argument':'expertidle-package-that-does-not-exist-040'},timeout=60)
        self.assertFalse(result['ok']);self.assertNotEqual(result['returncode'],0);self.assertTrue(result['partial_possible'])
        self.assertNotIn('Successfully installed',result['output'])


if __name__=='__main__':unittest.main()
