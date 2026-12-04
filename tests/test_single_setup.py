"""Discovery/update core plus static Windows/bootstrap contracts.

The latter are explicitly NOT execution of PowerShell, WPF or PE on Windows.
Actual emitted EXE resources are independently checked by inspect_installer.py.
"""
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from expertidle.installation import inspect_installation,discover_installations,compare_versions,update_mode,write_location
from expertidle.distribution import ensure_install_root
ROOT=Path(__file__).resolve().parents[1]

class DiscoveryTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def install(self,name='Custom folder/ExpertIDLE',version='0.3.0-qt.8'):
        root=ensure_install_root(self.root/name)
        state={'product':'ExpertIDLE','schema':1,'version':version,'release':'versions/'+version,'runtime':'runtimes/fixture','base_python':'C:/Python315/python.exe','desktop_shortcut':False}
        (root/'current.json').write_text(json.dumps(state),encoding='utf-8');return root
    def test_numeric_prerelease_9_before_10(self):self.assertLess(compare_versions('0.3.0-qt.9','0.3.0-qt.10'),0)
    def test_stable_after_preview(self):self.assertGreater(compare_versions('0.3.0','0.3.0-qt.99'),0)
    def test_core_version_order(self):self.assertGreater(compare_versions('0.4.0-qt.1','0.3.0'),0)
    def test_identical_versions(self):self.assertEqual(compare_versions('0.3.0-qt.9','0.3.0-qt.9'),0)
    def test_invalid_version(self):
        with self.assertRaises(ValueError):compare_versions('../x','0.3.0')
    def test_alphabetical_semver(self):self.assertLess(compare_versions('1.0.0-alpha','1.0.0-beta'),0)
    def test_numeric_identifier_before_letters(self):self.assertLess(compare_versions('1.0.0-a.3','1.0.0-a.beta'),0)
    def test_prefix_before_extended(self):self.assertLess(compare_versions('1.0.0-a','1.0.0-a.1'),0)
    def test_mode_new_install(self):self.assertEqual(update_mode(None,'0.3.0-qt.9'),'install')
    def test_mode_update(self):self.assertEqual(update_mode('0.3.0-qt.8','0.3.0-qt.9'),'update')
    def test_mode_same(self):self.assertEqual(update_mode('0.3.0-qt.9','0.3.0-qt.9'),'repair')
    def test_no_silent_downgrade(self):
        with self.assertRaisesRegex(ValueError,'более новая'):update_mode('0.3.0-qt.10','0.3.0-qt.9')
    def test_custom_install_is_found(self):
        root=self.install();found,bad=discover_installations([('registry',root)])
        self.assertEqual(found[0].root,root.resolve());self.assertEqual(bad,[])
    def test_duplicates_do_not_create_second_choice(self):
        root=self.install();found,bad=discover_installations([('registry',root),('profile',root),('default',root)])
        self.assertEqual(len(found),1)
    def test_stale_path_not_executed_or_created(self):
        missing=self.root/'missing';self.assertEqual(discover_installations([('registry',missing)]),([],[]));self.assertFalse(missing.exists())
    def test_foreign_directory_rejected(self):
        other=self.root/'foreign';other.mkdir();(other/'notes.txt').write_text('mine')
        found,bad=discover_installations([('registry',other)]);self.assertFalse(found);self.assertEqual(len(bad),1);self.assertEqual((other/'notes.txt').read_text(),'mine')
    def test_corrupt_registered_state_reports_error(self):
        root=self.install();(root/'current.json').write_text('{broken')
        found,bad=discover_installations([('registry',root)]);self.assertFalse(found);self.assertEqual(len(bad),1)
    def test_wrong_product_rejected(self):
        root=self.install();(root/'.expertidle-install.json').write_text('{"schema":1,"product":"Other"}')
        with self.assertRaises(ValueError):inspect_installation(root)
    def test_escape_in_state_rejected(self):
        root=self.install();state=json.loads((root/'current.json').read_text());state['release']='versions/../../outside';(root/'current.json').write_text(json.dumps(state))
        with self.assertRaises(ValueError):inspect_installation(root)
    def test_missing_runtime_still_recognised(self):
        root=self.install();self.assertEqual(inspect_installation(root).version,'0.3.0-qt.8')
    def test_multiple_installations_preserved_for_choice(self):
        a=self.install('A');b=self.install('B');found,bad=discover_installations([('registry',a),('default',b)])
        self.assertEqual([i.root for i in found],[a,b]);self.assertEqual(bad,[])
    def test_unicode_paths(self):
        root=self.install('Мои программы/Аксолотль');self.assertEqual(inspect_installation(root).root,root)
    def test_profile_hint_does_not_rewrite_settings(self):
        profile=self.root/'profile';profile.mkdir();p=profile/'settings.json';p.write_bytes(b'keep exactly\r\n')
        root=self.install();write_location(profile,root,'0.3.0-qt.9')
        self.assertEqual(p.read_bytes(),b'keep exactly\r\n');self.assertEqual(json.loads((profile/'installation.json').read_text())['root'],str(root))
    def test_discovery_is_read_only(self):
        root=self.install();before={p.name:p.read_bytes() for p in root.iterdir()}
        discover_installations([('registry',root)]);self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})

class WindowsSetupSourceContracts(unittest.TestCase):
    def test_setup_loads_discovery_before_default(self):
        text=(ROOT/'windows/setup_discover.ps1').read_text(encoding='utf-8-sig');self.assertLess(text.index('Find-ExpertInstallations $Destination'),text.index("Put 'default'"))
    def test_existing_interpreter_preferred(self):
        text=(ROOT/'windows/setup_discover.ps1').read_text(encoding='utf-8-sig');self.assertLess(text.index('$entry.State.base_python'),text.index('HKCU:\\Software\\Python'))
    def test_multiple_requires_selection(self):
        text=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('if(install_count>1&&selected<0)return',text);self.assertIn('downgrade',text)
    def test_native_has_install_selection_and_version(self):
        text=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('ID_INSTANCES',text);self.assertIn('EID_VERSION',text);self.assertIn('install_versions',text)
    def test_sfx_waits_for_setup_before_cleanup(self):
        text=(ROOT/'windows/setup_single.c').read_text();self.assertLess(text.index('WaitForSingleObject(pi.hProcess'),text.index('cleanup(root,0)'))
    def test_sfx_as_user_random_temp_and_no_console(self):
        text=(ROOT/'windows/setup_single.c').read_text();self.assertIn('BCryptGenRandom(0,random,16,2)',text);self.assertNotIn('runas',text.lower());self.assertIn('write_bytes(path,data,n,1)',text)
    def test_sfx_extract_hash_before_script_execution(self):
        text=(ROOT/'windows/setup_single.c').read_text();self.assertLess(text.index('extract_verified(201,script'),text.index('CreateProcessW(host'));self.assertIn('Get-FileHash',(ROOT/'windows/setup_extract.ps1.in').read_text())
    def test_sfx_no_injection_command_from_user(self):
        text=(ROOT/'windows/setup_single.c').read_text();self.assertIn('argc!=3',text);self.assertIn('weq(argv[1],L"--self-test")',text);self.assertIn('quote(cmd,CAP,argv[2])',text);self.assertIn('CreateProcessW(host,cmd',text);self.assertNotIn('powershell.exe',text.lower())
    def test_cleanup_does_not_follow_reparse_points(self):
        text=(ROOT/'windows/setup_single.c').read_text();self.assertIn('attributes&0x400',text);self.assertIn('if(depth>64)return',text)
    def test_source_builder_provided(self):self.assertTrue((ROOT/'tools/build_single_installer.py').is_file());self.assertTrue((ROOT/'tools/build_native_setup.py').is_file())
    def test_backend_blocks_downgrade_before_stage(self):
        text=(ROOT/'windows/install_worker.py').read_text();self.assertLess(text.index('mode=update_mode('),text.index('info,release=stage_release('))

if __name__=='__main__':unittest.main()
