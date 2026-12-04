"""Live design-token rendering. Theme data is validated and never executed."""
from __future__ import annotations
import re
from ..visual_settings import TOKENS,RAW,color_profile
_active=color_profile()
_state={}

def T(key):
    return _active.get(key,TOKENS.get(key,{}).get('default','#FF00FF'))

def TSS(source):
    def replace(match):
        key=RAW.get(match.group(0).upper())
        return T(key) if key else match.group(0)
    return re.sub(r'#[0-9a-fA-F]{6}(?![0-9a-fA-F])',replace,str(source))

def theme_rgba(key,alpha):
    from PySide6.QtGui import QColor
    value=QColor(T(key));value.setAlpha(max(0,min(255,int(alpha))));return value

def rgba_style(source):
    def replace(match):
        r,g,b=map(int,match.group(1,2,3));key=RAW.get(f'#{r:02X}{g:02X}{b:02X}')
        if not key:return match.group(0)
        value=T(key)[-6:];rgb=[int(value[i:i+2],16) for i in (0,2,4)]
        return 'rgba('+','.join(map(str,rgb))+','+match.group(4)+')'
    return re.sub(r'rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([.0-9]+)\s*\)',replace,str(source))

def theme_styles(widget,factory):
    # Factories retain semantic roles rather than resolved colors. Theme changes
    # re-evaluate them without rebuilding widgets or changing their contents.
    widget._expert_theme_style=factory
    widget.setStyleSheet(rgba_style(factory()))

def system_is_light():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    app=QApplication.instance()
    return bool(app and app.styleHints().colorScheme()==Qt.ColorScheme.Light)

def activate(settings,refresh=False):
    global _active,_state
    _state=settings
    _active=color_profile(settings.get('theme','Expert Night'),settings.get('custom_themes',{}),system_is_light())
    from .design import C
    for key in C:C[key]=T('base.'+key)
    if refresh:refresh_widgets()

def refresh_widgets():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QColor
    from PySide6.QtCore import QByteArray
    from .design import apply_style,svg,Button,VectorMark
    app=QApplication.instance()
    if app is None:return
    apply_style(app)
    for widget in app.allWidgets():
        factory=getattr(widget,'_expert_theme_style',None)
        if factory:widget.setStyleSheet(rgba_style(factory()))
        if isinstance(widget,Button):widget.renderer.load(QByteArray(svg(widget.glyph or 'code',C_color(widget.tone))))
        if isinstance(widget,VectorMark) and hasattr(widget,'glyph'):
            widget.renderer.load(QByteArray(svg(widget.glyph,T('base.violet'))))
        if hasattr(widget,'highlighter') and hasattr(widget.highlighter,'refresh_theme'):widget.highlighter.refresh_theme()
        if hasattr(widget,'diff_highlighter'):widget.diff_highlighter.refresh_theme()
        if hasattr(widget,'update_selections'):widget.update_selections()
        if hasattr(widget,'refresh_theme'):widget.refresh_theme()
        widget.update()
    app._expert_theme_last=_state
    if not getattr(app,'_expert_theme_hook',False):
        app.styleHints().colorSchemeChanged.connect(lambda *_: activate(app._expert_theme_last,True) if app._expert_theme_last.get('theme')=='System' else None)
        app._expert_theme_hook=True

def C_color(tone):
    return T('base.'+tone) if tone in ('cyan','pink','violet','green','amber') else T('base.muted')
