"""Windows-only, isolated visual/DPI exercise. Never writes the real profile.

Captured QWidget window surfaces are evidence of the capture operation,
not a claim that DWM glass is visible or that a monitor presents 60 FPS.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import traceback
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report={'schema':1,'platform':platform.platform(),'python':sys.version,'status':'NOT_RUN',
        'computer_use':False,'user_profile_modified':False,'os_dpi_changed':False,
        'native_visual_review':'NOT_RUN','presented_fps':'NOT_RUN','cases':[],
        'capture_scope':'own test windows only; no full desktop screenshots'}
    target=args.output/'native-report.json'
    if os.name!='nt':
        report['reason']='Native Windows APIs and a real Windows desktop are required.'
        target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return 2
    window=None;app=None
    try:
        # A native run must not inherit simulated/offscreen DPI from previous tests.
        for key in ('QT_SCALE_FACTOR','QT_SCREEN_SCALE_FACTORS','QT_QPA_PLATFORM','QT_QPA_OFFSCREEN_CONFIG'):
            report.setdefault('discarded_test_environment',{})[key]=os.environ.pop(key,None)
        os.environ['QT_QPA_PLATFORM']='windows'
        from expertidle.native_windows import enable_dpi_awareness, WinAPI
        report['dpi_request']=enable_dpi_awareness()
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFont
        from PySide6.QtTest import QTest
        from expertidle.qtui.window import Window
        from expertidle.qtui.preferences import PreferencesDialog
        from expertidle.qtui.design import apply_style
        from expertidle.storage import Settings
        from expertidle.documents import Document
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app=QApplication([]);apply_style(app);api=WinAPI()
        report['qt_backend']=app.platformName()
        import dataclasses
        report['capabilities']=dataclasses.asdict(api.capabilities())
        with tempfile.TemporaryDirectory(prefix='ExpertIDLE-native-visual-') as directory:
            settings=Settings(Path(directory)/'profile')
            settings.data.update(windows_backdrop='auto',glass_enabled=True,reduced_motion=False)
            window=Window(settings,restore=False);window.resize(1240,840)
            editor=window.add_document(Document(text='# Проверка чёткости: ШЩЙ 0123456789 () [] {}\nfor n in range(3):\n    print(n)\n',title='dpi_probe.py'))
            window.show();QTest.qWait(700)
            screens=app.screens();report['screens_available']=len(screens)
            for index,screen in enumerate(screens):
                g=screen.availableGeometry()
                window.windowHandle().setScreen(screen)
                window.resize(min(1240,g.width()),min(840,g.height()))
                window.move(g.x()+max(0,(g.width()-window.width())//2),g.y()+max(0,(g.height()-window.height())//2))
                QTest.qWait(650)
                for mode in ('acrylic','mica','off'):
                    window.apply_preferences({'windows_backdrop':mode})
                    QTest.qWait(450)
                    hwnd=int(window.winId());metrics=api.dpi(hwnd);dpr=window.devicePixelRatioF()
                    result=window._native_backdrop.result.to_dict()
                    same_dpi=abs(metrics['dpi']/96-dpr)<0.02
                    name=f'screen-{index}-{mode}'
                    pix=window.grab();pix.save(str(args.output/(name+'-qt.png')))
                    # Capture only the widget tree. Screen pixels could include
                    # another application obscuring the test window, so no screen
                    # capture is performed. DWM material remains a separate gate.
                    case={'screen':index,'mode':mode,'dpi':metrics,'qt_dpr':dpr,'backdrop':result,
                        'native_dpi_match':same_dpi,'image':name+'-qt.png',
                        'dwm_capture':'NOT_RUN: own-widget capture only','window_opacity':window.windowOpacity(),
                        'status':'PASS' if same_dpi and metrics['per_monitor_v2'] and window.windowOpacity()==1 else 'FAIL'}
                    if mode!='off' and result['status']=='FAILED':case['status']='FAIL'
                    # System-disabled/unsupported materials are legitimate opaque fallbacks.
                    report['cases'].append(case)
                prefs=PreferencesDialog(window,window.data,'appearance');prefs.show();QTest.qWait(500)
                prefs.grab().save(str(args.output/f'screen-{index}-settings.png'))
                report['cases'].append({'screen':index,'dialog':'settings','dpi':api.dpi(int(prefs.winId())),
                    'backdrop':prefs._native_backdrop.result.to_dict() if hasattr(prefs,'_native_backdrop') else {},'status':'CAPTURED'})
                prefs.reject();prefs.deleteLater();QTest.qWait(180)
            report['mixed_monitor_dpi']='EXERCISED' if len({round(s.devicePixelRatio(),2) for s in screens})>1 else 'NOT_RUN: no different-DPI screens'
            report['status']='FAIL' if any(x['status']=='FAIL' for x in report['cases']) else 'CAPTURED'
            window.shutdown();window.hide();window.deleteLater();window=None;QTest.qWait(200)
    except BaseException as exc:
        report.update(status='FAIL',error=f'{type(exc).__name__}: {exc}',traceback=traceback.format_exc())
    finally:
        if window:
            try:window.shutdown();window.hide()
            except Exception:pass
        target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return 1 if report['status']=='FAIL' else 0

if __name__=='__main__':raise SystemExit(main())
