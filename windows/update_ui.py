"""Windowed entry point from the already installed Qt runtime."""
from pathlib import Path
import argparse
import os
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--package',type=Path,required=True);parser.add_argument('--destination',type=Path,required=True)
    parser.add_argument('--package-sha256',required=True);parser.add_argument('--cleanup-package',action='store_true')
    parser.add_argument('--base-python',type=Path,required=True);parser.add_argument('--wait-pid',type=int,default=0);parser.add_argument('--auto-start',action='store_true')
    args=parser.parse_args()
    from expertidle.storage import config_directory
    profile=config_directory();profile.mkdir(parents=True,exist_ok=True)
    if sys.stdout is None:sys.stdout=open(profile/'updater-ui.log','a',encoding='utf-8',buffering=1)
    if sys.stderr is None:sys.stderr=sys.stdout
    from expertidle.native_windows import enable_dpi_awareness
    enable_dpi_awareness()
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import QApplication,QMessageBox
    from expertidle.qtui.design import apply_style,app_icon
    from expertidle.qtui.update_dialog import UpdateDialog
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    
    if __import__('os').name=='nt':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ExpertXDA.ExpertIDLE.Updater')
    app=QApplication([]);apply_style(app);app.setWindowIcon(app_icon())
    try:dialog=UpdateDialog(args.package,args.destination,args.base_python,wait_pid=args.wait_pid,
        package_sha256=args.package_sha256,cleanup_package=args.cleanup_package)
    except Exception as exc:
        if args.cleanup_package:
            from expertidle.distribution import discard_staged_archive
            try:discard_staged_archive(args.package)
            except OSError:pass
        QMessageBox.critical(None,'Обновление ExpertIDLE',str(exc));return 1
    dialog.show()
    if args.auto_start:QTimer.singleShot(0,dialog.start_or_open)
    return app.exec()

if __name__=='__main__':raise SystemExit(main())
