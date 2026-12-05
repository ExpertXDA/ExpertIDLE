"""Verify the Qt workspace inside the exact launcher from an .eidupdate."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import site
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def capture(output, verify):
    import json
    import winreg
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from expertidle.native_windows import enable_dpi_awareness
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.preferences import PreferencesDialog
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    enable_dpi_awareness()
    app = QApplication([])
    apply_style(app)
    window = Window(Settings(Path.cwd() / 'profile'), restore=False)
    try:
        window.resize(1160, 760)
        window.show()
        QTest.qWait(450)
        backdrop = window._native_backdrop
        caps = backdrop.backend.capabilities()
        assert app.platformName() == 'windows'
        assert os.environ.get('EXPERTIDLE_NATIVE_HOST') == '1'
        assert window.grab().save(str(output / 'window.png'))
        preferences = PreferencesDialog(window, window.data)
        preferences.show()
        QTest.qWait(350)
        assert preferences.grab().save(str(output / 'appearance.png'))
        assert preferences.material_status.grab().save(str(output / 'material.png'))
        status = preferences.material_status.text()
        preferences.reject()
        QTest.qWait(200)
        chrome = window.main_chrome
        if verify:
            import ctypes as ct
            from ctypes import wintypes

            user = backdrop.backend.api.user
            user.ClientToScreen.argtypes = [wintypes.HWND, ct.POINTER(wintypes.POINT)]
            user.ClientToScreen.restype = wintypes.BOOL
            user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user.SendMessageW.restype = ct.c_ssize_t

            def hit_test(x, y):
                ratio = window.devicePixelRatioF()
                point = wintypes.POINT(round(x * ratio), round(y * ratio))
                assert user.ClientToScreen(backdrop.hwnd, ct.byref(point))
                packed = (point.x & 0xffff) | ((point.y & 0xffff) << 16)
                return user.SendMessageW(backdrop.hwnd, 0x0084, 0, packed)

            assert hit_test(2, 2) == 13  # HTTOPLEFT
            assert hit_test(window.width() - 3, 60) == 11  # HTRIGHT
            for button, expected in ((chrome.minimize, 1), (chrome.maximize, 9), (chrome.close_button, 1)):
                center = button.mapTo(window, button.rect().center())
                assert hit_test(center.x(), center.y()) == expected
            QTest.mouseClick(chrome.minimize, Qt.MouseButton.LeftButton)
            assert window.isMinimized()
            window.showNormal()
            QTest.qWait(120)
        QTest.mouseClick(chrome.maximize, Qt.MouseButton.LeftButton)
        QTest.qWait(160)
        assert window.isMaximized()
        if verify:
            assert chrome.maximize.symbol == 'restore'
        assert window.grab().save(str(output / 'maximized.png'))
        QTest.mouseClick(chrome.maximize, Qt.MouseButton.LeftButton)
        QTest.qWait(160)
        assert not window.isMaximized()
        if verify:
            assert chrome.maximize.symbol == 'maximize'
        window.apply_preferences({'theme': 'Classic Light'})
        QTest.qWait(240)
        assert window.grab().save(str(output / 'classic-light.png'))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion') as key:
            os_build = int(winreg.QueryValueEx(key, 'CurrentBuildNumber')[0])
        report = {
            'pid': os.getpid(), 'system_build': os_build,
            'process_reported_build': caps.build, 'composition': caps.composition,
            'material_status': status, 'dwm': backdrop.result.to_dict(),
            'layered': backdrop.backend.api.layered(backdrop.hwnd),
            'dpi': backdrop.backend.api.dpi(backdrop.hwnd),
            'maximize_restore': 'PASS', 'captures': 'Qt widget grab',
            'caption_hit_test': 'PASS' if verify else 'NOT_RUN',
            'qt_scale': window.devicePixelRatioF(),
        }
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        if verify:
            assert caps.build == os_build, report
            assert report['layered'] == (backdrop.result.effective == 'transparent'), report
            if caps.composition and caps.transparency and not caps.high_contrast and not caps.remote:
                from expertidle.native_windows import MIN_BUILD
                if os_build >= MIN_BUILD:
                    assert backdrop.result.applied and window.property('nativeBackdropActive'), report
            window.motion.set_reduced(True)
            chrome.close_button.setFocus()
            QTest.keyClick(chrome.close_button, Qt.Key.Key_Space)
            assert not window.isVisible()
    finally:
        window.shutdown()
        window.hide()


def main():
    from expertidle.distribution import extract_archive
    from windows.runtime_host import python_dll_path, write_launcher_config

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-Chrome-') as name:
        root = Path(name)
        payload = root / 'payload'
        extract_archive(args.package, payload)
        launcher = root / 'ExpertIDLE.exe'
        shutil.copyfile(payload / 'windows/ExpertIDLE.exe', launcher)
        base = Path(sys._base_executable)
        write_launcher_config(root, base, python_dll_path())
        paths = [str(payload), *site.getsitepackages(), str(ROOT)]
        (root / 'launch.pyw').write_text(
            f'import sys\nfrom pathlib import Path\nsys.path[:0] = {paths!r}\n'
            f'from tools.check_native_chrome import capture\ncapture(Path({str(output)!r}), {args.verify!r})\n',
            encoding='utf-8',
        )
        env = os.environ.copy()
        env['QT_QPA_PLATFORM'] = 'windows'
        with subprocess.Popen([str(launcher)], env=env) as process:
            try:
                code = process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
            if code:
                raise RuntimeError(f'Native launcher exited with {process.returncode}')
        print((output / 'report.json').read_text(encoding='utf-8'))


if __name__ == '__main__':
    main()
