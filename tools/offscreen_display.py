"""Give Qt's real offscreen plugin a desktop large enough for DPI captures.

Configuration is supported by Qt's qoffscreenintegration.cpp. This changes the
virtual display geometry, not the application or rendered pixels. It is not a
substitute for a native Windows compositor or physical-monitor DPI testing.
"""
from pathlib import Path
import json
import os

def configure(directory:Path,scale:float=1.0):
    if os.environ.get('QT_QPA_PLATFORM')!='offscreen':return
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/f'offscreen-{scale:g}.json'
    data={'screens':[{'name':'Automated virtual desktop','x':0,'y':0,
        'width':round(1920*scale),'height':round(1200*scale),'logicalDpi':96,'logicalBaseDpi':96,'dpr':1.0}],
        'windowFrameMargins':True,'synchronousWindowSystemEvents':False}
    path.write_text(json.dumps(data,indent=2),encoding='utf-8')
    # Qt separates platform arguments on ':'. A Windows absolute path such as
    # C:\... is therefore split at the drive letter, and the offscreen plugin
    # aborts while loading its truncated JSON filename. Use a relative argument
    # on the same drive; fail clearly instead of crashing for another drive.
    try:
        argument = os.path.relpath(path.resolve(), Path.cwd()).replace('\\', '/')
    except ValueError as exc:
        raise ValueError('Offscreen evidence must be on the current working drive.') from exc
    os.environ['QT_QPA_PLATFORM']='offscreen:configfile='+argument


def configure_fonts():
    """Use installed Windows fonts when its offscreen backend has no font DB.

    Call after QApplication construction and before widget construction. This
    affects test processes only; no fonts are copied into source or distribution.
    """
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    if os.name != 'nt' or QApplication.platformName() != 'offscreen':
        return {'source': 'platform', 'families': len(QFontDatabase.families())}
    before = len(QFontDatabase.families())
    loaded = []
    if not before:
        directory = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'Fonts'
        for name in ('segoeui.ttf', 'segoeuib.ttf', 'segoeuisl.ttf',
                     'consola.ttf', 'consolab.ttf', 'seguiemj.ttf'):
            path = directory / name
            if path.is_file() and QFontDatabase.addApplicationFont(str(path)) >= 0:
                loaded.append(name)
        if not loaded:
            raise RuntimeError('Windows offscreen has no fonts; UI evidence would be unreadable.')
    return {'source': 'installed-system-fonts' if loaded else 'platform',
            'families_before': before, 'families': len(QFontDatabase.families()),
            'loaded': loaded, 'fonts_redistributed': False}
