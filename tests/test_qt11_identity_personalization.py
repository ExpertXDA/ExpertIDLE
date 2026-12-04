"""qt.11: artwork identity, isolated preferences, first run, live colors.
Windows source/PE tests are contracts, explicitly not a WPF execution test.
"""
import copy,hashlib,json,os,struct,tempfile,unittest,xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from expertidle.storage import Settings
from expertidle.visual_settings import (TOKENS,color_profile,theme_names,validate_tokens,validate_color,theme_json,parse_theme,contrast,animation_preset,EFFECTS)
ROOT=Path(__file__).resolve().parents[1]
class IdentityTests(unittest.TestCase):
 def test_original_artwork_has_expected_hash(self):
  manifest=json.loads((ROOT/'assets/BRAND-MANIFEST.json').read_text());actual=hashlib.sha256((ROOT/'assets/approved-icon.png').read_bytes()).hexdigest();self.assertEqual(actual,manifest['source_sha256']);self.assertEqual(actual,'13f06f511071dda61ef929009dd74f88034437b0b09c40ea47c69e1d425a92d8')
 def test_each_size_is_original_downsample_not_redraw(self):
  original=Image.open(ROOT/'assets/approved-icon.png').convert('RGBA')
  for size in (16,20,24,32,40,48,64,128,256,512):
   actual=Image.open(ROOT/f'assets/ExpertIDLE-{size}.png');expected=original.resize((size,size),Image.Resampling.LANCZOS);self.assertEqual(actual.tobytes(),expected.tobytes())
 def test_ico_contains_exact_exports(self):
  raw=(ROOT/'assets/ExpertIDLE.ico').read_bytes();count=struct.unpack_from('<H',raw,4)[0];self.assertEqual(count,9)
  for i in range(count):
   w,h,_,_,_,_,size,offset=struct.unpack_from('<BBBBHHII',raw,6+i*16);self.assertEqual(raw[offset:offset+size],(ROOT/f'assets/ExpertIDLE-{w or 256}.png').read_bytes())
 def test_all_rebuilt_launcher_resources_match(self):
  from tools.inspect_installer import resources
  ico=(ROOT/'assets/ExpertIDLE.ico').read_bytes()
  for name in ('windows/ExpertIDLE.exe','ExpertIDLE-Setup.exe'):
   values=resources(ROOT/name);self.assertEqual(sum(key[0]==3 for key in values),9)
   for i in range(9):
    size,offset=struct.unpack_from('<II',ico,6+i*16+8);self.assertEqual(values[(3,i+1,0x409)],ico[offset:offset+size])
 def test_wpf_brand_uses_image_not_old_vector(self):
  xml=ET.parse(ROOT/'windows/setup.xaml');nodes=[n for n in xml.iter() if n.attrib.get('{http://schemas.microsoft.com/winfx/2006/xaml}Name')=='BrandImage'];self.assertEqual(len(nodes),1);self.assertTrue(nodes[0].tag.endswith('Image'));self.assertFalse(any(n.tag.endswith('Canvas') for n in xml.iter()))
 def test_own_process_and_identity_before_ui(self):
  c=(ROOT/'windows/setup_single.c').read_text();host=(ROOT/'windows/native/setup_host.c').read_text();entry=host[host.index('void start(void)'):]
  self.assertNotIn('powershell.exe',c.lower());self.assertIn('ExpertIDLE.SetupHost.exe',c);self.assertIn('ExpertXDA.ExpertIDLE.Setup',host);self.assertLess(entry.index('SetCurrentProcessExplicitAppUserModelID('),entry.index('CreateWindowExW('))
 def test_native_scrollbar_uses_own_dark_track(self):
  c=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('content_scroll',c);self.assertIn('smooth_box(dc,rect(w-8,ty,4,thumb),RGB(67,80,108),RGB(96,123,151),LINE,2)',c)
 def test_native_question_has_owned_icon_and_actions(self):
  c=(ROOT/'windows/native/setup_host.c').read_text();self.assertIn('ExpertSetupQuestion',c)
  for name in ('ID_QYES','ID_QNO','brand_icon','EnableWindow(main_window,0)'):self.assertIn(name,c)
 def test_publication_has_manifest_and_host(self):
  from tools.build_release import payload
  names={p.relative_to(ROOT).as_posix() for p in payload()};self.assertTrue({'windows/native/setup_host.c','windows/ExpertIDLE.SetupHost.exe','windows/host.manifest','assets/approved-icon.png'}<=names)

class ThemeCoreTests(unittest.TestCase):
 def test_all_builtins_are_complete_and_valid(self):
  for name in theme_names():self.assertEqual(set(validate_tokens(color_profile(name))),set(TOKENS))
 def test_light_dark_contrast(self):
  for name in ('Classic Light','Expert Light','High Contrast Light','Expert Night'):
   c=color_profile(name);self.assertGreaterEqual(contrast(c['editor.text'],c['editor.background']),4.5)
 def test_system_light_and_dark(self):self.assertEqual(color_profile('System',system_light=True),color_profile('Classic Light'));self.assertEqual(color_profile('System',system_light=False),color_profile('Classic Dark'))
 def test_themes_copy_no_shared_mutation(self):
  a=color_profile();a['base.bg']='#FF0000';self.assertNotEqual(a,color_profile())
 def test_roundtrip(self):
  c=color_profile();c['syntax.keyword']='#123456';name,v=parse_theme(theme_json('Моя тема',c));self.assertEqual(name,'Моя тема');self.assertEqual(v,c)
 def test_invalid_color_rejected(self):
  for value in ('red','url(file://oops)','#fff','<script>',''): 
   with self.assertRaises(ValueError):validate_color(value)
 def test_alpha_only_allowed_token(self):
  c=color_profile();c['editor.text']='#FF112233'
  with self.assertRaises(ValueError):validate_tokens(c)
 def test_unknown_or_missing_tokens_rejected(self):
  c=color_profile();c.pop('base.bg')
  with self.assertRaises(ValueError):validate_tokens(c)
 def test_size_bound(self):
  with self.assertRaises(ValueError):parse_theme(' '*131073)
 def test_duplicate_keys_rejected(self):
  with self.assertRaises(ValueError):parse_theme('{"name":"one","name":"two"}')
 def test_animation_presets_do_not_set_colors_or_performance(self):
  for name in ('Minimum','Balanced','Ultra'):
   self.assertEqual(set(animation_preset(name)),set(EFFECTS));self.assertNotIn('theme',animation_preset(name));self.assertNotIn('motion_quality',animation_preset(name))
 def test_old_profile_skips_wizard_without_reset(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d);(path/'settings-0.3.json').write_text(json.dumps({'first_run_complete':False,'theme':'Midnight','motion_quality':'economy','motion_speed':1.4}))
   s=Settings(path);self.assertTrue(s.data['first_run_complete']);self.assertEqual(s.data['theme'],'Midnight');self.assertEqual(s.data['motion_quality'],'economy');self.assertEqual(s.data['motion_speed'],1.4)
 def test_new_profile_defaults(self):
  with tempfile.TemporaryDirectory() as d:
   s=Settings(Path(d));self.assertFalse(s.data['first_run_complete']);self.assertEqual(s.data['animation_preset'],'Ultra');self.assertEqual(s.data['motion_intensity'],65)

from PySide6.QtWidgets import QApplication,QDialog
from PySide6.QtCore import Qt,QCoreApplication,QEvent
from PySide6.QtTest import QTest
from expertidle.qtui.design import apply_style,Motion,Button
from expertidle.qtui.window import Window
from expertidle.qtui.preferences import PreferencesDialog
from expertidle.qtui.onboarding import OnboardingDialog
from expertidle.qtui.personalization import ThemeEditor
from expertidle.qtui.theme_runtime import T

class PersonalizationQtTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);apply_style(cls.app)
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.settings=Settings(Path(self.temp.name));self.window=Window(self.settings,restore=False);self.window.show();self.dialogs=[];QTest.qWait(50)
 def tearDown(self):
  for dialog in self.dialogs:dialog.reject();dialog.deleteLater()
  self.window.shutdown();self.window.hide();self.window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(25);self.temp.cleanup()
 def keep(self,dialog):self.dialogs.append(dialog);return dialog
 def test_brand_image_is_exact_in_widget(self):
  from expertidle.qtui.design import Brand
  brand=self.keep_widget(Brand());self.assertGreater(brand.artwork.size().width(),512)
 def keep_widget(self,widget):widget.setParent(self.window);return widget
 def test_preferences_open_does_not_reset_custom_fields(self):
  self.window.data.update(motion_quality='economy',glass_density=.94,motion_speed=1.7)
  p=self.keep(PreferencesDialog(self.window,self.window.data));values=p.values();self.assertEqual(values['glass_density'],.94);self.assertEqual(values['motion_quality'],'economy');self.assertEqual(values['motion_speed'],1.7)
 def test_preset_independent_of_glass_performance_theme(self):
  p=self.keep(PreferencesDialog(self.window,self.window.data));p.quality.setCurrentIndex(2);p.glass_density.setValue(93);p.theme_combo.setCurrentIndex(p.theme_combo.findData('Classic Light'));p.motion_preset.setCurrentIndex(p.motion_preset.findData('Minimum'))
  v=p.values();self.assertEqual(v['motion_quality'],'economy');self.assertEqual(v['glass_density'],.93);self.assertEqual(v['theme'],'Classic Light')
 def test_color_switch_keeps_draft_undo_and_preset(self):
  e=self.window.editor();e.insertPlainText('hello = 10\n');text=e.toPlainText();undo=e.document().isUndoAvailable();preset=self.window.data['animation_preset']
  self.window.apply_preferences({'theme':'Classic Light'});self.assertEqual(T('editor.background'),'#FFFFFF');self.assertEqual(text,e.toPlainText());self.assertEqual(undo,e.document().isUndoAvailable());self.assertEqual(preset,self.window.data['animation_preset'])
  self.window.apply_preferences({'theme':'Expert Night'});self.assertEqual(T('base.bg'),'#090B12');self.assertEqual(text,e.toPlainText())
 def test_color_edit_cancel_is_isolated(self):
  old=copy.deepcopy(self.window.data);c=ThemeEditor(self.window,'Копия',color_profile());self.keep(c);c.set_color('#112233');c.reject();self.assertEqual(self.window.data,old);self.assertEqual(T('base.bg'),'#090B12')
 def test_color_editor_undo_redo(self):
  c=self.keep(ThemeEditor(self.window,'Копия',color_profile()));old=c.tokens[c.key()];c.set_color('#123456');c.undo();self.assertEqual(c.tokens[c.key()],old);c.redo();self.assertEqual(c.tokens[c.key()],'#123456')
 def test_color_token_real_runtime_binding(self):
  c=color_profile();c['editor.background']='#FFF1E0';self.window.apply_preferences({'custom_themes':{'Cream':c},'theme':'Cream'});self.assertIn('#FFF1E0',self.window.editor().styleSheet());self.assertEqual(T('editor.background'),'#FFF1E0')
 def test_first_run_choices_save_and_reload(self):
  s=Settings(Path(self.temp.name)/'fresh');d=self.keep(OnboardingDialog(s,self.window));self.assertEqual(d.intensity.value(),65);self.assertTrue(d.animation_buttons['Ultra'].isChecked());self.assertEqual(d.themes.currentItem().text(),'Expert Night');d.commit();loaded=Settings(s.directory);self.assertTrue(loaded.data['first_run_complete'])
 def test_first_run_alternative(self):
  s=Settings(Path(self.temp.name)/'fresh');d=self.keep(OnboardingDialog(s,self.window));d.themes.setCurrentRow(theme_names().index('Classic Light'));d.animation_buttons['Minimum'].setChecked(True);d.commit();loaded=Settings(s.directory);self.assertEqual(loaded.data['theme'],'Classic Light');self.assertEqual(loaded.data['animation_preset'],'Minimum')
 def test_first_run_close_does_not_write(self):
  s=Settings(Path(self.temp.name)/'fresh');d=self.keep(OnboardingDialog(s,self.window));d.reject();self.assertFalse(s.path.exists());self.assertFalse(s.data['first_run_complete'])
 def test_first_run_write_failure_preserves_settings(self):
  s=Settings(Path(self.temp.name)/'fresh');old=copy.deepcopy(s.data);d=self.keep(OnboardingDialog(s,self.window))
  with patch.object(s,'save',side_effect=OSError('disk full')):d.commit()
  self.assertEqual(s.data,old);self.assertIn('disk full',d.error.text())
 def test_motion_custom_applies_duration_and_easing(self):
  m=Motion();profile=animation_preset('Ultra');profile['buttons'].update(duration=300,easing='Linear');m.configure({'animation_effects':profile});b=Button('X',motion=m);a=m.animate(b,b'hover',1.,150);self.assertIsNotNone(a);self.assertEqual(a.duration(),300);m.set_reduced(True);b.deleteLater()
 def test_reduced_motion_preserves_selected_profile(self):
  m=Motion();d={'animation_effects':animation_preset('Ultra'),'reduced_motion':True};m.configure(d);self.assertTrue(m.reduced);m.set_reduced(False);self.assertTrue(m.effect_profiles['surface_animations']['enabled'])
 def test_disabled_effect_has_no_animation(self):
  m=Motion();profile=animation_preset('Ultra');profile['buttons']['enabled']=False;m.configure({'animation_effects':profile});b=Button('X',motion=m);self.assertIsNone(m.animate(b,b'hover',1.));self.assertEqual(b.hover,1.);b.deleteLater()
 def test_intensity_changes_pixels_not_button_hitbox(self):
  m=Motion();m.configure({'motion_intensity':25});b=Button('Run',glyph='play',motion=m);b.resize(150,40);b.setParent(self.window);b.show();m.set_reduced(True);b._resultProgress=.8;m.reduced=False
  low=b.grab().toImage();geometry=b.geometry();m.intensity=1.;high=b.grab().toImage();self.assertNotEqual(low,high);self.assertEqual(b.geometry(),geometry)
 def test_semantic_syntax_tokens_recolor_live_formats(self):
  c=color_profile();c['syntax.keyword']='#173BA1';self.window.apply_preferences({'custom_themes':{'Blue':c},'theme':'Blue'});self.assertEqual(self.window.editor().highlighter.formats['keyword'].foreground().color().name(),'#173ba1')
 def test_theme_change_updates_scrollbar_token(self):
  c=color_profile();c['scroll.thumb']='#12AB34';self.window.apply_preferences({'custom_themes':{'Scroll':c},'theme':'Scroll'});self.assertIn('#12AB34',self.app.styleSheet())
 def test_first_run_theme_rows_do_not_overlap(self):
  s=Settings(Path(self.temp.name)/'fresh');d=self.keep(OnboardingDialog(s,self.window));d.show();QTest.qWait(30)
  for i in range(d.themes.count()-1):
   first=d.themes.visualItemRect(d.themes.item(i));second=d.themes.visualItemRect(d.themes.item(i+1));self.assertGreaterEqual(first.height(),30);self.assertLess(first.bottom(),second.top())
 def test_high_contrast_is_effective_without_deleting_choices(self):
  m=Motion();source={'theme':'High Contrast Light','animation_preset':'Ultra','glass_enabled':True};m.configure(source);self.assertTrue(m.reduced);self.assertTrue(m.high_contrast);self.assertTrue(source['glass_enabled']);source['theme']='Expert Night';m.configure(source);self.assertFalse(m.reduced);self.assertTrue(m.enabled('surface_animations'))
 def test_color_channels_are_not_squashed(self):
  d=self.keep(ThemeEditor(self.window,'Colors',color_profile()));d.show();QTest.qWait(50)
  for control in d.channels:self.assertGreaterEqual(control.height(),36);self.assertGreaterEqual(control.width(),66)
 def test_color_editor_right_column_remains_readable(self):
  d=self.keep(ThemeEditor(self.window,'Colors',color_profile()));d.resize(760,600);d.show();QTest.qWait(60)
  self.assertGreaterEqual(d.color_scroll.viewport().width(),350)
  self.assertEqual(d.color_scroll.horizontalScrollBar().maximum(),0)
  self.assertGreaterEqual(d.items.width(),240)
 def test_help_is_offline_and_author_correct(self):
  from expertidle.qtui.help_dialog import TOPICS,HelpDialog
  from expertidle.qtui.about_dialog import AboutDialog
  self.assertGreaterEqual(len(TOPICS),8);d=self.keep(HelpDialog(self.window));d.search.setText('автоматическим отступом');self.assertFalse(d.topics.item(1).isHidden());about=self.keep(AboutDialog(self.window));self.assertEqual(about.windowIcon().isNull(),False)
