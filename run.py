"""Qt entry point; does not download anything. Use bootstrap.py for setup."""
from __future__ import annotations
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys


def main():
    from expertidle.native_windows import enable_dpi_awareness
    enable_dpi_awareness()
    from expertidle.storage import config_directory
    directory=config_directory();directory.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(directory/'startup-qt.log',maxBytes=1_000_000,backupCount=2,encoding='utf-8')
    if sys.stdout is None:sys.stdout=open(directory/'stdout.log','a',encoding='utf-8',buffering=1)
    if sys.stderr is None:sys.stderr=open(directory/'stderr.log','a',encoding='utf-8',buffering=1)
    logging.basicConfig(level=logging.INFO,handlers=[handler],format='%(asctime)s %(levelname)s %(message)s')
    lock=None
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
    except ImportError:
        text='Qt не установлен. Запустите ExpertIDLE-Setup.exe для восстановления компонентов.'
        logging.exception(text)
        if __import__('os').name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,text,'ExpertIDLE',16)
        else:print(text)
        return 2
    try:
        from expertidle.recovery import InstanceLock
        lock=InstanceLock(directory)
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        import os
        if os.name=='nt':
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ExpertXDA.ExpertIDLE')
        app=QApplication(sys.argv);app.setApplicationName('ExpertIDLE');app.setOrganizationName('ExpertX_DA');app.setQuitOnLastWindowClosed(True)
        from expertidle.qtui.design import apply_style,app_icon
        apply_style(app);app.setWindowIcon(app_icon())
        from expertidle.storage import Settings
        settings=Settings();open_details=False
        if not settings.data.get('first_run_complete',False):
            from expertidle.qtui.onboarding import OnboardingDialog
            wizard=OnboardingDialog(settings);wizard.exec();open_details=wizard.details
        from expertidle.qtui.window import Window
        window=Window(settings)
        if open_details:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,window.preferences)
        def uncaught(kind,value,traceback):
            logging.error('Unhandled GUI callback',exc_info=(kind,value,traceback))
            window.error(f'{kind.__name__}: {value} • подробности в startup-qt.log')
        sys.excepthook=uncaught
        for path in sys.argv[1:]:
            if Path(path).is_file():window.open_path(path)
        window.show();return app.exec()
    except Exception:
        logging.exception('Startup failed')
        import traceback
        traceback.print_exc()
        if __import__('os').name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'Не удалось запустить ExpertIDLE. Журнал: '+str(directory/'startup-qt.log'),'ExpertIDLE',16)
        return 1
    finally:
        if lock:lock.close()

if __name__=='__main__':raise SystemExit(main())
