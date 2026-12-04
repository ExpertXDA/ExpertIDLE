from __future__ import annotations
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QLabel

from expertidle.storage import Settings
from expertidle.qtui.presets import theme_names, animation_names, animation_preset, theme_preset
from expertidle.qtui.about_dialog import AboutDialog


class PresetTests(unittest.TestCase):
    def test_theme_lists_include_light_and_default(self):
        names = theme_names()
        self.assertIn('Expert Night', names)
        self.assertIn('Expert Light', names)
        self.assertIn('Classic Light', names)
        self.assertEqual(theme_preset('Expert Night')['bg'], '#090B12')

    def test_animation_lists_include_ultra(self):
        names = animation_names()
        self.assertEqual(names[0], 'Minimum')
        self.assertIn('Ultra', names)
        ultra = animation_preset('Ultra')
        self.assertEqual(ultra['motion_quality'], 'full')
        self.assertTrue(ultra['surface_animations'])

    def test_settings_defaults_expose_new_presets(self):
        with tempfile.TemporaryDirectory() as d:
            settings = Settings(Path(d))
            self.assertEqual(settings.data['theme'], 'Expert Night')
            self.assertEqual(settings.data['animation_preset'], 'Ultra')
            self.assertFalse(settings.data['first_run_complete'])


class AboutDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_about_dialog_mentions_author(self):
        dialog = AboutDialog()
        labels = [w.text() for w in dialog.findChildren(QLabel)]
        merged = '\n'.join(labels)
        self.assertIn('ExpertIDLE', merged)
        self.assertIn('ExpertX_DA', merged)
        self.assertIn('Лёгкая, красивая и удобная Python IDE', merged)
        dialog.close()


if __name__ == '__main__':
    unittest.main()
