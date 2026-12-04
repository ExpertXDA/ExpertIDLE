"""Measure a source-launched Qt workspace in an isolated temporary profile.

This does not measure installed native-host startup or compositor presentation.
Run without concurrent tests to obtain comparable timing and CPU measurements.
"""
from __future__ import annotations

import time
STARTED = time.perf_counter()

import argparse
import ctypes
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def memory():
    if os.name != 'nt':
        return {'status': 'NOT_MEASURED'}
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('page_faults', wintypes.DWORD),
                    *[(name, ctypes.c_size_t) for name in (
                        'peak_working_set', 'working_set', 'peak_paged', 'paged',
                        'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile', 'private')]]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = wintypes.HANDLE
    query = ctypes.windll.psapi.GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not query(process(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return {'rss_mib': counters.working_set / 1048576,
            'private_mib': counters.private / 1048576}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--scale', type=float, default=1)
    parser.add_argument('--idle-seconds', type=float, default=60)
    parser.add_argument('--visual', action='store_true')
    parser.add_argument('--backend', choices=('offscreen', 'windows'), default='offscreen')
    args = parser.parse_args()
    if not 0 <= args.idle_seconds <= 120:
        parser.error('--idle-seconds must be between 0 and 120')
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM=args.backend, QT_SCALE_FACTOR=str(args.scale),
                      PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    from tools.offscreen_display import configure, configure_fonts
    configure(args.output, args.scale)
    from PySide6 import __version__ as qt_version
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from expertidle.qtui.design import apply_style
    from expertidle.qtui.window import Window
    from expertidle.storage import Settings

    report = {'schema': 1, 'platform': platform.platform(), 'python': sys.version,
              'qt': qt_version, 'backend': args.backend, 'scale': args.scale,
              'scope': 'Source-launched Qt, fresh process/profile; filesystem cache uncontrolled.',
              'installed_native_host': 'NOT_RUN', 'presented_fps': 'NOT_MEASURED',
              'computer_use': False}
    app = QApplication([])
    report['fonts'] = configure_fonts()
    apply_style(app)
    with tempfile.TemporaryDirectory(prefix='ExpertIDLE-baseline-probe-') as directory:
        os.environ['EXPERTIDLE_CONFIG_DIR'] = directory
        settings = Settings(Path(directory))
        settings.data['first_run_complete'] = True
        # Do not inherit an installed or user's chosen interpreter.
        settings.data['interpreter'] = sys.executable
        window = Window(settings, restore=False, start_kernel=False)
        try:
            window.resize(1460, 920)
            window.show()
            app.processEvents()
            report['source_process_to_first_events_ms'] = (time.perf_counter() - STARTED) * 1000
            editor = window.editor()
            editor.setFocus()
            before = editor.toPlainText()
            editor.moveCursor(editor.textCursor().MoveOperation.End)
            marker = '\n# baseline input probe\n'
            QTest.keyClicks(editor, marker.replace('\n', ' '))
            report['initial_input_delivered'] = editor.toPlainText() == before + marker.replace('\n', ' ')
            editor.undo()
            until = time.monotonic() + 20
            while (editor.analysis_timer.isActive() or window.analysis.process is not None
                   or not window.analysis.requests.empty() or not window.analysis.results.empty()
                   or window.motion.active):
                if time.monotonic() > until:
                    raise RuntimeError('Baseline did not reach idle within 20 seconds')
                QTest.qWait(25)
            QTest.qWait(250)
            report['memory_before_idle'] = memory()
            samples = []
            cpu_start, wall_start = time.process_time(), time.perf_counter()
            while time.perf_counter() - wall_start < args.idle_seconds:
                QTest.qWait(250)
                samples.append(memory())
            elapsed = time.perf_counter() - wall_start
            report['idle_seconds'] = elapsed
            report['idle_gui_cpu_percent_one_core'] = (time.process_time() - cpu_start) / elapsed * 100
            report['idle_active_motion'] = len(window.motion.active)
            report['python_threads'] = [thread.name for thread in threading.enumerate()]
            report['idle_memory_samples'] = samples
            if samples and 'rss_mib' in samples[0]:
                report['idle_rss_p95_mib'] = sorted(s['rss_mib'] for s in samples)[int((len(samples)-1)*.95)]
            latency = []
            for _ in range(100):
                start = time.perf_counter()
                QTest.keyClicks(editor, 'x')
                app.processEvents()
                latency.append((time.perf_counter() - start) * 1000)
            report['typing_100_chars_delivered'] = editor.toPlainText().endswith('x' * 100)
            report['qt_key_and_events_median_ms'] = statistics.median(latency)
            report['qt_key_and_events_p95_ms'] = sorted(latency)[94]
            report['input_to_pixel'] = 'NOT_MEASURED: Qt event delivery is not screen presentation'
            if args.visual:
                # Capture readable source instead of the end of the typing
                # stress line, with its intentionally shifted horizontal bar.
                editor.setPlainText(before)
                editor.document().setModified(False)
                editor.moveCursor(editor.textCursor().MoveOperation.Start)
                editor.horizontalScrollBar().setValue(0)
                editor.verticalScrollBar().setValue(0)
                shots = []
                for theme, motion in (('Expert Night', False), ('Classic Light', False),
                                      ('Expert Night', True), ('Classic Light', True)):
                    window.apply_preferences({'theme': theme, 'reduced_motion': motion})
                    QTest.qWait(400)
                    name = theme.lower().replace(' ', '-') + ('-reduced' if motion else '-ultra') + '.png'
                    image = window.grab()
                    if not image.save(str(args.output / name)):
                        raise OSError('Could not save real Qt capture')
                    shots.append({'file': name, 'pixels': [image.width(), image.height()],
                                  'dpr': image.devicePixelRatio()})
                report['real_qt_captures'] = shots
            report['status'] = 'MEASURED'
        finally:
            window.shutdown()
            window.hide()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
    (args.output / 'probe.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'backend': args.backend,
                      'first_events_ms': report['source_process_to_first_events_ms'],
                      'idle_cpu': report['idle_gui_cpu_percent_one_core']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
