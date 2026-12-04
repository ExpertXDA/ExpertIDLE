from pathlib import Path
import tempfile
import unittest
from expertidle.storage import TextFile, FileChangedError, Settings, atomic_write, MAX_FILE_BYTES

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.outside_temp=tempfile.TemporaryDirectory();self.outside=Path(self.outside_temp.name)
    def tearDown(self):self.temp.cleanup();self.outside_temp.cleanup()
    def symlink(self,target,link,*,directory=False):
        try:link.symlink_to(target,target_is_directory=directory)
        except (NotImplementedError,OSError) as exc:self.skipTest('symlinks unavailable: '+str(exc))
    def test_unicode_path_and_content(self):
        path=self.root/'Папка с пробелами'/'пример.py'
        model=TextFile();model.save('print("Привет 🐍")\n',path)
        loaded,text=TextFile.load(path)
        self.assertEqual(text,'print("Привет 🐍")\n');self.assertEqual(loaded.encoding,'utf-8')
    def test_crlf_round_trip(self):
        path=self.root/'a.py';raw=b'x=1\r\nprint(x)\r\n';path.write_bytes(raw)
        model,text=TextFile.load(path);self.assertEqual(model.newline,'\r\n');model.save(text)
        self.assertEqual(path.read_bytes(),raw)
    def test_utf8_bom_preserved(self):
        path=self.root/'a.py';raw=b'\xef\xbb\xbfprint(1)\n';path.write_bytes(raw)
        model,text=TextFile.load(path);model.save(text);self.assertEqual(path.read_bytes(),raw)
    def test_cp1251_cookie_preserved(self):
        path=self.root/'a.py';raw='# coding: cp1251\nprint("Привет")\n'.encode('cp1251');path.write_bytes(raw)
        model,text=TextFile.load(path);model.save(text);self.assertEqual(path.read_bytes(),raw)
    def test_external_edit_conflict(self):
        path=self.root/'a.py';path.write_text('a=1\n');model,text=TextFile.load(path);path.write_text('a=2\n')
        with self.assertRaises(FileChangedError):model.save(text)
        self.assertEqual(path.read_text(),'a=2\n')
        model.save(text,force=True);self.assertEqual(path.read_text(),'a=1\n')
    def test_external_delete_conflict(self):
        path=self.root/'a.py';path.write_text('a=1');model,text=TextFile.load(path);path.unlink()
        with self.assertRaises(FileChangedError):model.save(text)
    def test_mixed_newlines_rejected_without_change(self):
        path=self.root/'a.py';raw=b'x=1\r\nx=2\n';path.write_bytes(raw)
        with self.assertRaises(ValueError):TextFile.load(path)
        self.assertEqual(path.read_bytes(),raw)
    def test_binary_file_rejected(self):
        path=self.root/'a.dat';path.write_bytes(b'abc\x00def')
        with self.assertRaises(ValueError):TextFile.load(path)
    def test_size_limit(self):
        path=self.root/'a.txt';path.write_bytes(b'a'*(MAX_FILE_BYTES+1))
        with self.assertRaises(ValueError):TextFile.load(path)
    def test_bad_settings_recover_defaults(self):
        (self.root/'settings.json').write_text('{not json')
        self.assertEqual(Settings(self.root).data['font_size'],13)
    def test_settings_validate_and_persist(self):
        (self.root/'settings.json').write_text('{"font_size":999,"files":["a.py",null,123],"wrap":"wrong"}')
        s=Settings(self.root);self.assertEqual(s.data['font_size'],28);self.assertEqual(s.data['files'],['a.py']);self.assertFalse(s.data['wrap'])
        s.data['theme']='Midnight';s.save();self.assertEqual(Settings(self.root).data['theme'],'Midnight')
    def test_settings_symlink_never_overwrites_target(self):
        target=self.outside/'victim';target.write_bytes(b'keep')
        self.symlink(target,self.root/'settings-0.3.json')
        settings=Settings(self.root);settings.data['theme']='Midnight'
        with self.assertRaises(OSError):settings.save()
        self.assertEqual(target.read_bytes(),b'keep')
    def test_profile_directory_symlink_is_rejected(self):
        target=self.outside/'profile';target.mkdir()
        link=self.root/'linked-profile';self.symlink(target,link,directory=True)
        with self.assertRaises(OSError):Settings(link)
    def test_atomic_write_leaves_no_temp(self):
        path=self.root/'a.txt';atomic_write(path,b'one');atomic_write(path,b'two')
        self.assertEqual(path.read_bytes(),b'two');self.assertEqual(list(self.root.iterdir()),[path])
    def test_trailing_newline_not_invented(self):
        path=self.root/'a.py';path.write_bytes(b'x = 1');model,text=TextFile.load(path);model.save(text)
        self.assertEqual(path.read_bytes(),b'x = 1')
    def test_unicode_encoding_failure_does_not_truncate(self):
        path=self.root/'a.py';raw=b'# coding: ascii\nx=1\n';path.write_bytes(raw);model,text=TextFile.load(path)
        with self.assertRaises(UnicodeError):model.save(text+'# Привет\n')
        self.assertEqual(path.read_bytes(),raw)
