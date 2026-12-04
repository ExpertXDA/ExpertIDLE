"""Native policy/ABI contract tests. FakeAPI cases are NOT Windows execution."""
from __future__ import annotations
import ctypes
import dataclasses
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET
from expertidle.native_windows import (Capabilities, BackdropBackend, BackdropResult, Margins,
    choose_backdrop, DWMWA_SYSTEMBACKDROP_TYPE, BACKDROPS)
from expertidle.storage import Settings
ROOT=Path(__file__).resolve().parents[1]

class FakeAPI:
    def __init__(self):
        self.caps=Capabilities(True,22621,True,True,False,False)
        self.calls=[];self.values={};self.fail_set=False;self.fail_extend=False;self.fail_get=False;self.mismatch=False;self.is_layered=False;self.valid_hwnd=True
    def capabilities(self):return self.caps
    def valid(self,h):return self.valid_hwnd
    def layered(self,h):return self.is_layered
    def set(self,h,a,v):
        self.calls.append(('set',h,a,v));self.values[a]=v
        return -2147024809 if self.fail_set and a==38 and v!=1 else 0
    def get(self,h,a):return (-1 if self.fail_get else 0, 1 if self.mismatch else self.values.get(a,0))
    def extend(self,h,enable):
        self.calls.append(('extend',h,enable));return -1 if enable and self.fail_extend else 0

class PolicyTests(unittest.TestCase):
    def setUp(self):self.c=Capabilities(True,22621,True,True,False,False)
    def test_auto_requests_acrylic(self):self.assertEqual(choose_backdrop('auto',self.c),('acrylic',''))
    def test_mica_not_acrylic(self):self.assertEqual(choose_backdrop('mica',self.c),('mica',''))
    def test_explicit_acrylic(self):self.assertEqual(choose_backdrop('acrylic',self.c)[0],'acrylic')
    def test_off(self):self.assertEqual(choose_backdrop('off',self.c)[0],'off')
    def test_no_windows(self):self.assertEqual(choose_backdrop('auto',Capabilities())[1],'not_windows')
    def test_old_windows(self):self.assertEqual(choose_backdrop('auto',dataclasses.replace(self.c,build=22000))[1],'requires_windows_11_22621')
    def test_dwm_disabled(self):self.assertEqual(choose_backdrop('auto',dataclasses.replace(self.c,composition=False))[1],'composition_disabled')
    def test_system_transparency_disabled(self):self.assertEqual(choose_backdrop('auto',dataclasses.replace(self.c,transparency=False))[1],'system_transparency_disabled')
    def test_system_contrast(self):self.assertEqual(choose_backdrop('auto',dataclasses.replace(self.c,high_contrast=True))[1],'high_contrast')
    def test_app_contrast(self):self.assertEqual(choose_backdrop('auto',self.c,high_contrast=True)[1],'high_contrast')
    def test_remote_session(self):self.assertEqual(choose_backdrop('auto',dataclasses.replace(self.c,remote=True))[1],'remote_session')
    def test_glass_disabled(self):self.assertEqual(choose_backdrop('acrylic',self.c,glass=False)[0],'off')
    def test_invalid_value_fails_closed(self):self.assertEqual(choose_backdrop('anything',self.c)[0],'off')
    def test_margin_abi_16_bytes(self):self.assertEqual(ctypes.sizeof(Margins),16)
    def test_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            s=Settings(Path(d));s.data['windows_backdrop']='mica';s.save();self.assertEqual(Settings(Path(d)).data['windows_backdrop'],'mica')
    def test_invalid_persisted_value_normalized(self):
        with tempfile.TemporaryDirectory() as d:
            s=Settings(Path(d));s.data['windows_backdrop']='wrong';s.save();self.assertEqual(Settings(Path(d)).data['windows_backdrop'],'off')

class NativeContractTests(unittest.TestCase):
    def setUp(self):self.api=FakeAPI();self.b=BackdropBackend(self.api)
    def test_readback_required(self):
        r=self.b.apply(123,'acrylic');self.assertTrue(r.applied);self.assertEqual(r.readback,3)
    def test_mica_contract(self):self.assertEqual(self.b.apply(123,'mica').readback,2)
    def test_hresult_failure_falls_back(self):
        self.api.fail_set=True;r=self.b.apply(123);self.assertFalse(r.applied);self.assertEqual(self.api.values[38],1)
    def test_extension_failure_restores_frame(self):
        self.api.fail_extend=True;r=self.b.apply(123);self.assertFalse(r.applied);self.assertEqual(self.api.calls[-1],('extend',123,False))
    def test_readback_mismatch_is_failure(self):
        self.api.mismatch=True;self.assertEqual(self.b.apply(123).status,'FAILED');self.assertEqual(self.api.values[38],1)
    def test_readback_error_is_failure(self):
        self.api.fail_get=True;self.assertFalse(self.b.apply(123).applied)
    def test_layered_window_rejected(self):
        self.api.is_layered=True;self.assertEqual(self.b.apply(123).reason,'layered_window');self.assertNotIn(('extend',123,True),self.api.calls)
    def test_zero_handle_no_api_writes(self):self.assertEqual(self.b.apply(0).reason,'invalid_hwnd');self.assertEqual(self.api.calls,[])
    def test_invalid_handle_no_api_writes(self):self.api.valid_hwnd=False;self.assertEqual(self.b.apply(123).reason,'invalid_hwnd');self.assertEqual(self.api.calls,[])
    def test_disable_clears_native_effect(self):self.b.apply(123);self.b.apply(123,'off');self.assertEqual(self.api.values[38],1)
    def test_policy_change_clears_effect(self):
        self.b.apply(123);self.api.caps=dataclasses.replace(self.api.caps,high_contrast=True);self.assertEqual(self.b.apply(123).reason,'high_contrast');self.assertEqual(self.api.values[38],1)
    def test_readback_never_claims_visual_verification(self):self.assertFalse(self.b.apply(123).to_dict()['native_visual_verified'])
    def test_native_exception_becomes_fallback(self):
        self.api.extend=lambda *_:(_ for _ in ()).throw(OSError('simulated'));self.assertEqual(self.b.apply(123).status,'FAILED')

    def test_opaque_mode_retains_dark_caption(self):
        self.b.apply(123,'off');self.assertIn(('set',123,20,1),self.api.calls)
    def test_environment_can_disable_system_glass_without_profile_write(self):
        from unittest.mock import patch
        with patch.dict('os.environ',{'EXPERTIDLE_NO_SYSTEM_GLASS':'1'}):
            r=self.b.apply(123,'acrylic');self.assertEqual(r.reason,'disabled_by_environment');self.assertFalse(r.applied)
    def test_thread_context_requested_before_native_windows(self):
        text=(ROOT/'expertidle/native_windows.py').read_text()
        self.assertIn('SetThreadDpiAwarenessContext',text)

class InstallerSourceTests(unittest.TestCase):
    """Native C/source contracts, not Windows execution. Replaces obsolete WPF contracts."""
    def setUp(self):
        self.c=(ROOT/'windows/native/setup_host.c').read_text()
        self.ps=(ROOT/'windows/setup_discover.ps1').read_text(encoding='utf-8-sig')
    def test_owned_chrome_with_native_system_behavior(self):
        for x in ('WM_NCCALCSIZE','WM_NCHITTEST','owned_hit_test','ShowWindow(hwnd,6)'):self.assertIn(x,self.c)
    def test_dpi_before_window_creation(self):
        entry=self.c[self.c.index('void start(void)'):];self.assertLess(entry.index('SetProcessDpiAwarenessContext'),entry.index('CreateWindowExW'))
    def test_no_winforms_or_wpf_required(self):self.assertNotIn('Windows.Forms',self.c);self.assertNotIn('PresentationFramework',self.ps)
    def test_approved_artwork_resources_used(self):self.assertIn('LoadImageW(module,PTR_RES(1)',self.c);self.assertIn('DrawIconEx',self.c)
    def test_palette_present(self):
        for x in ('RGB(121,223,255)','RGB(255,153,200)','RGB(9,11,18)','RGB(243,245,255)'):self.assertIn(x,self.c)
    def test_adaptive_scroll_layout(self):self.assertIn('child_layout',self.c);self.assertIn('content_scroll',self.c);self.assertIn('WM_SIZE',self.c)
    def test_preview_does_not_run_worker(self):self.assertIn('if(self_test)',self.c);self.assertIn('else if(local)start_discovery',self.c)
    def test_known_backend_preserved(self):
        for x in ('install_worker.py','--package ','--status ','--cancel-file '):self.assertIn(x,self.c)
    def test_alpha_only_transient_not_density(self):
        self.assertIn('closing?130:170',self.c)
        self.assertNotIn('&~(IPTR)0x80000',self.c)
        self.assertIn('SetLayeredWindowAttributes(main_window,0,255,2)',self.c)
    def test_system_reduced_motion(self):self.assertIn('SystemParametersInfoW(0x1042',self.c);self.assertIn('reduced=!client_animation',self.c)
    def test_worker_process_hidden(self):self.assertIn('0x08000000',self.c);self.assertIn('CreateNoWindow=$true',self.ps)
    def test_async_python_probe(self):self.assertIn('Poll',self.c.title());self.assertIn('ReadToEndAsync',self.ps);self.assertIn('WaitForExit(5000)',self.ps)
    def test_no_automatic_install_on_show(self):
        entry=self.c[self.c.index('void start(void)'):];self.assertNotIn('start_install();',entry);self.assertIn('start_discovery',entry)
    def test_native_sources_in_package_rules(self):
        from tools.build_release import payload
        names={p.relative_to(ROOT).as_posix() for p in payload()};self.assertIn('windows/native/setup_host.c',names);self.assertIn('windows/native/win32_min.h',names)
    def test_discovery_readonly(self):self.assertNotIn('SetValueEx',self.ps);self.assertNotIn('Set-ItemProperty',self.ps)

class NativeHarnessSourceTests(unittest.TestCase):
    def test_native_gate_emits_not_run_on_linux(self):
        import os,subprocess,sys,json
        if os.name=='nt':self.skipTest('Negative non-Windows gate only')
        with tempfile.TemporaryDirectory() as d:
            p=subprocess.run([sys.executable,str(ROOT/'tools/native_visual_check.py'),'--output',d],capture_output=True,timeout=20)
            self.assertEqual(p.returncode,2)
            data=json.loads((Path(d)/'native-report.json').read_text())
            self.assertEqual(data['status'],'NOT_RUN');self.assertEqual(data['cases'],[])
    def test_native_capture_is_not_desktop_or_install(self):
        text=(ROOT/'windows/native/setup_host.c').read_text();part=text[text.index('static void run_self_test(void){'):text.index('static int register_window')]
        self.assertIn('capture_window(main_window',part);self.assertIn('installation_performed',part);self.assertNotIn('start_install(',part)
    def test_native_capture_has_six_factors(self):
        self.assertIn('96,120,144,168,192,240',(ROOT/'windows/native/setup_host.c').read_text())
    def test_native_gate_never_claims_fps_or_glass(self):
        text=(ROOT/'tools/native_visual_check.py').read_text()
        self.assertIn("'native_visual_review':'NOT_RUN'",text);self.assertIn("'presented_fps':'NOT_RUN'",text)
    def test_native_updates_layout_on_dpi(self):
        text=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('if(msg==0x2e0)',text);self.assertIn('dpi=LOWORD(w);fonts()',text)
    def test_no_screen_pixels_are_captured(self):
        text=(ROOT/'tools/native_visual_check.py').read_text()
        self.assertNotIn('grabWindow(',text);self.assertIn('pix=window.grab()',text)
    def test_scripts_referenced_exist(self):
        for path in ('windows/capture_setup.ps1','windows/setup_native.cs','windows/setup.xaml','tools/native_visual_check.py','windows/visual_check.ps1','WINDOWS_VISUAL_CHECK.cmd'):
            self.assertTrue((ROOT/path).is_file(),path)
    def test_no_global_os_changes_in_native_test(self):
        text=(ROOT/'tools/native_visual_check.py').read_text()
        self.assertNotIn('SetValueEx',text);self.assertNotIn('ChangeDisplaySettings',text)
        self.assertIn('TemporaryDirectory',text)
    def test_script_with_native_probe_preserves_unicode(self):
        text=(ROOT/'windows/setup_discover.ps1').read_text(encoding='utf-8-sig');self.assertIn('[Text.Encoding]::Unicode',text);self.assertIn('setup-error.log',text)

if __name__=='__main__':unittest.main()
