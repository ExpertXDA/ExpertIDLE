import unittest

from tools.build_release import payload, source_files


class ReleaseContentsTests(unittest.TestCase):
    def test_update_contains_installed_code_and_not_build_inputs(self):
        names = payload()
        self.assertIn('windows/ExpertIDLE.exe', names)
        self.assertIn('windows/install_worker.py', names)
        self.assertIn('NOTICE', names)
        self.assertFalse(any(name.startswith(('tests/', 'tools/', 'verification/')) for name in names))

    def test_source_archive_keeps_native_test_fixture_without_binaries(self):
        names = source_files()
        self.assertIn('tests/native_paint_bridge.c', names)
        self.assertIn('windows/native/setup_host.c', names)
        self.assertIn('tools/build_release.py', names)
        self.assertNotIn('windows/ExpertIDLE.exe', names)
        self.assertFalse(any(name.startswith(('verification/', 'windows/build')) for name in names))
