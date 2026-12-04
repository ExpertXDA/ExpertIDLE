"""Local Windows HWND/DWM evidence for preview.4. No Computer Use or external VM."""
from __future__ import annotations
from pathlib import Path
import json,os,sys,tempfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    if os.name!='nt':raise SystemExit('Windows only')
    out=ROOT/'verification'/'040'/'native-visual-preview4';out.mkdir(parents=True,exist_ok=True)
    os.environ.pop('QT_QPA_PLATFORM',None)
    from PySide6.QtCore import QCoreApplication,QEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from expertidle.storage import Settings
    from expertidle.qtui.window import Window
    from expertidle.qtui.design import apply_style,app_icon
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    temp=tempfile.TemporaryDirectory();window=Window(Settings(Path(temp.name)/'profile'),restore=False)
    errors=[];sys.excepthook=lambda kind,error,tb:errors.append(kind.__name__+': '+str(error))
    try:
        window.resize(1280,780);window.show();window.raise_();QTest.qWait(900);app.processEvents()
        controller=window._native_backdrop;controller.apply();QTest.qWait(200);app.processEvents()
        hwnd=int(window.winId());api=controller.backend.api
        dpi=api.dpi(hwnd) if api is not None else {};layered=api.layered(hwnd) if api is not None else None
        capture=window.screen().grabWindow(hwnd);capture_path=out/'main-window-native.png';capture.save(str(capture_path))
        report={'status':'PASS' if controller.result.applied and layered is False and window.main_chrome is not None else 'FAIL',
                'platform':QApplication.platformName(),'hwnd':hwnd,'backdrop':controller.result.to_dict(),'layered':layered,
                'dpi':dpi,'custom_chrome':window.main_chrome is not None,'frameless':bool(window.windowFlags()&0x800),
                'window_opacity':window.windowOpacity(),'capture':str(capture_path),'capture_size':[capture.width(),capture.height()],
                'computer_use':False,'external_vm':False,'presented_fps':'NOT_MEASURED','errors':errors}
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        if report['status']!='PASS':raise SystemExit(1)
    finally:
        window.shutdown();window.hide();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);QTest.qWait(40);temp.cleanup()

if __name__=='__main__':main()
