"""Capture the real start page in a disposable profile; never a DWM/FPS claim."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--scale', type=float, default=1)
    parser.add_argument('--theme', default='Expert Night')
    parser.add_argument('--width', type=int, default=1500)
    args = parser.parse_args();args.output.mkdir(parents=True, exist_ok=True)
    os.environ['QT_QPA_PLATFORM'] = 'offscreen';os.environ['QT_SCALE_FACTOR'] = str(args.scale)
    from tools.offscreen_display import configure, configure_fonts
    configure(args.output)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    app = QApplication([]);fonts = configure_fonts()
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.recent_projects import record, pin
    from expertidle.storage import Settings
    apply_style(app)
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE Welcome capture ') as directory:
        root = Path(directory)
        settings = Settings(root / 'profile');settings.data.update(theme=args.theme, reduced_motion=True)
        for name in ('Наброски Python', 'Обработка данных', 'Переименованный проект'):
            path = root / name
            if name != 'Переименованный проект':path.mkdir()
            settings.data['recent_projects'] = record(settings.data['recent_projects'], str(path))
        settings.data['recent_projects'] = pin(settings.data['recent_projects'], str(root / 'Наброски Python'), True)
        window = Window(settings);window.resize(args.width, 1000);window.show();window.window_transition.settle()
        try:
            deadline = time.monotonic() + 6
            while window.welcome.timer.isActive() and time.monotonic() < deadline:QTest.qWait(20)
            QTest.qWait(50)
            captured = window.grab();captured.save(str(args.output / 'welcome.png'))
            page = window.welcome
            report = {'backend': app.platformName(), 'scale': args.scale, 'dpr': captured.devicePixelRatio(),
                      'theme': args.theme, 'reduced_motion': True, 'fonts': fonts,
                      'pixels': [captured.width(), captured.height()], 'source_launch': True,
                      'worker_idle': page.manager.stats(), 'execution_started': window.kernel.process is not None,
                      'actions': {key: {'width': button.width(), 'height': button.height(),
                                  'text_width': button.fontMetrics().horizontalAdvance(button.text()),
                                  'shortcut_width': button.fontMetrics().horizontalAdvance(button.shortcut),
                                  'name': button.accessibleName()} for key, button in page.actions.items()},
                      'capture': 'welcome.png', 'dwm_acceptance': 'NOT_RUN'}
            (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps({'capture': str(args.output / 'welcome.png'), 'idle': report['worker_idle']}))
        finally:
            window.shutdown();window.hide();window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete);app.processEvents()
    return 0


if __name__ == '__main__':raise SystemExit(main())
