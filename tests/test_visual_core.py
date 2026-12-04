"""Pure/core checks for the visual update. Git work is isolated in temp repos."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from expertidle.gutter_diff import line_markers
from expertidle.gitservice import GitService
from expertidle.storage import Settings
from expertidle.kernel import Kernel


class VisualCoreTests(unittest.TestCase):
    def test_container_count_wording(self):
        from expertidle.inspection import preview
        for count,ending in [(0,'элементов'),(1,'элемент'),(2,'элемента'),(4,'элемента'),(5,'элементов'),(11,'элементов'),(21,'элемент'),(22,'элемента'),(111,'элементов')]:
            with self.subTest(count=count):self.assertEqual(preview([None]*count),f'list · {count} {ending}')
    def test_gutter_unchanged(self):self.assertEqual(line_markers('a\nb\n','a\nb\n'),{})
    def test_gutter_insert(self):self.assertEqual(line_markers('a\n','a\nb\n'),{2:'added'})
    def test_gutter_modify(self):self.assertEqual(line_markers('a\nb\n','a\nx\n'),{2:'modified'})
    def test_gutter_delete(self):self.assertEqual(line_markers('a\nb\nc\n','a\nc\n'),{2:'deleted'})
    def test_gutter_empty_buffer_delete(self):self.assertEqual(line_markers('a\n',''),{1:'deleted'})
    def test_gutter_new_file(self):self.assertEqual(line_markers('','a\nb\n'),{1:'added',2:'added'})
    def test_gutter_unicode(self):self.assertEqual(line_markers('аксолотль = "🐾"\n','аксолотль = "💜"\n'),{1:'modified'})
    def test_gutter_normalises_crlf_for_comparison(self):self.assertEqual(line_markers('a\r\nb\r\n','a\nb\n'),{})
    def test_gutter_size_is_bounded(self):
        with self.assertRaises(ValueError):line_markers('x'*1_000_001,'')
    def test_gutter_line_limit(self):
        with self.assertRaises(ValueError):line_markers('x\n'*12001,'')
    def test_visual_settings_persist_without_paths_lost(self):
        with tempfile.TemporaryDirectory() as d:
            s=Settings(Path(d));s.data.update(interpreter='C:/Python/python.exe',files=['C:/my.py'],aurora_enabled=False,palette_blur=False,tab_animations=False,motion_quality='economy',high_contrast=True,git_gutter=False);s.save()
            other=Settings(Path(d));self.assertEqual(other.data,s.data)
    def test_wrong_visual_setting_types_are_ignored(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'settings-0.3.json').write_text(json.dumps({'palette_blur':'false','motion_quality':12}))
            s=Settings(p);self.assertIs(s.data['palette_blur'],True);self.assertEqual(s.data['motion_quality'],'auto')
    @unittest.skipUnless(shutil.which('git'),'Git not available')
    def test_real_git_reads_head_and_compares_unsaved_text(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);GitService.command(root,'init','-q')
            path=root/'main.py';path.write_text('value = 1\n',encoding='utf-8')
            GitService.command(root,'add','--','main.py');GitService.command(root,'-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','fixture')
            result=GitService.execute({'action':'gutter','cwd':str(root),'path':str(path),'source':'value = 2\n','encoding':'utf-8'})
            self.assertEqual(result['markers'],{1:'modified'});self.assertEqual(path.read_text(),'value = 1\n')
    @unittest.skipUnless(shutil.which('git'),'Git not available')
    def test_real_git_rejects_path_outside_repository(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);GitService.command(root,'init','-q')
            with self.assertRaises(ValueError):GitService.execute({'action':'gutter','cwd':str(root),'path':str(root.parent/'outside.py'),'source':'x'})
    @unittest.skipUnless(os.name=='posix','POSIX SIGINT inheritance check')
    def test_worker_repairs_inherited_ignored_sigint(self):
        original=signal.getsignal(signal.SIGINT);kernel=Kernel()
        with tempfile.TemporaryDirectory() as d:
            try:
                signal.signal(signal.SIGINT,signal.SIG_IGN);kernel.start(sys.executable,Path(d))
                signal.signal(signal.SIGINT,original)
                def wait(predicate):
                    end=time.monotonic()+8;events=[]
                    while time.monotonic()<end:
                        events+=kernel.drain()
                        if any(predicate(e) for e in events):return events
                        time.sleep(.01)
                    self.fail(str(events[-8:]))
                wait(lambda e:e.get('type')=='hello');kernel.send({'op':'cell','source':'kept=19\nwhile True: pass'})
                wait(lambda e:e.get('state')=='busy');self.assertTrue(kernel.interrupt());wait(lambda e:e.get('state')=='ready')
                kernel.send({'op':'cell','source':'print(kept)'})
                events=wait(lambda e:e.get('state')=='ready');self.assertIn('19',''.join(e.get('text','') for e in events))
            finally:signal.signal(signal.SIGINT,original);kernel.stop()

if __name__=='__main__':unittest.main()
