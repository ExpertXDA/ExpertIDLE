"""Expert Night: resolution-independent painting and bounded motion."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import time
from collections import deque
from PySide6.QtCore import Qt, QSize, QRect, QRectF, Property, QPropertyAnimation, QEasingCurve, QByteArray, QPointF, QEvent, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QIcon, QLinearGradient, QPainterPath, QFontDatabase
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QFrame, QApplication, QTabBar, QToolButton, QWidget, QSizePolicy, QCheckBox, QHBoxLayout, QLabel, QMenu, QSlider

C = {'bg':'#090B12','panel':'#131521','raised':'#1B1E2F','hover':'#252A40',
     'line':'#30354B','muted':'#ACB2CD','faint':'#707A98','white':'#F3F5FF',
     'cyan':'#79DFFF','pink':'#FF99C8','violet':'#C8B6FF','green':'#A8DFC0','amber':'#F4D18F'}

PATHS = {
 'external':'<path d="M14 3h7v7M21 3L10 14M10 4H4v16h16v-6"/>',
 'send':'<path d="M3 3l18 9-18 9 4-9zM7 12h14"/>',
 'trash':'<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7"/>',
 'dots':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
 'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
 'play':'<path d="M8 5l11 7-11 7z"/>',
 'stop':'<rect x="6" y="6" width="12" height="12" rx="2"/>',
 'pause':'<path d="M8 5v14M16 5v14"/>',
 'plus':'<path d="M12 5v14M5 12h14"/>',
 'close':'<path d="M6 6l12 12M18 6L6 18"/>',
 'file':'<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6"/>',
 'folder':'<path d="M3 6h7l2 2h9v12H3z"/>',
 'save':'<path d="M4 3h13l3 3v15H4zM8 3v6h8V3M8 21v-8h8v8"/>',
 'search':'<circle cx="10" cy="10" r="6"/><path d="M15 15l6 6"/>',
 'terminal':'<path d="M4 6l6 6-6 6M13 18h7"/>',
 'git':'<circle cx="7" cy="5" r="2"/><circle cx="7" cy="19" r="2"/><circle cx="17" cy="6" r="2"/><path d="M7 7v10M17 8v3c0 4-10 2-10 6"/>',
 'bug':'<rect x="7" y="7" width="10" height="13" rx="5"/><path d="M9 7V5a3 3 0 016 0v2M12 8v11M3 10h4M17 10h4M3 15h4M17 15h4M5 21l3-3M16 18l3 3"/>',
 'settings':'<circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
 'chevron':'<path d="M9 5l7 7-7 7"/>',
 'down':'<path d="M5 9l7 7 7-7"/>',
 'refresh':'<path d="M20 10a8 8 0 10-1 8M20 4v6h-6"/>',
 'step':'<path d="M4 7h9a5 5 0 015 5v4M14 12l4 4 4-4M5 19h8"/>',
 'into':'<path d="M12 3v13M7 11l5 5 5-5M6 21h12"/>',
 'out':'<path d="M12 18V5M7 10l5-5 5 5M6 21h12"/>',
 'layout':'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 4v16M8 15h13"/>',
 'pin':'<path d="M8 3h8l-1 7 4 4H5l4-4zM12 14v7"/>',
 'check':'<path d="M4 12l5 5L20 6"/>',
 'warning':'<path d="M12 3L2 21h20zM12 9v5M12 17v1"/>',
 'code':'<path d="M8 6l-6 6 6 6M16 6l6 6-6 6M14 3l-4 18"/>',
 'layers':'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
 'undo':'<path d="M7 5l-4 4 4 4M3 9h11a6 6 0 010 12"/>',
 'redo':'<path d="M17 5l4 4-4 4M21 9H10a6 6 0 000 12"/>',
 'book':'<path d="M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1zM12 5v15"/>',
 'variables':'<path d="M8 3H6v7l-3 2 3 2v7h2M16 3h2v7l3 2-3 2v7h-2M10 12h4"/>',
}

def svg(name, color=None):
    if color is None:color=C['muted']
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
            +PATHS.get(name,PATHS['code'])+'</svg>').encode()


def icon(name, color=None):
    if color is None:color=C['muted']
    from pathlib import Path
    import tempfile, hashlib
    data=svg(name,color);directory=Path(tempfile.gettempdir())/'expertidle-icons-v3'
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/(hashlib.sha256(data).hexdigest()+'.svg')
    if not path.exists():
        from ..storage import atomic_write
        atomic_write(path,data)
    return QIcon(str(path))


def code_font(family='',size=13):
    """Prefer real monospace fonts installed on the current machine; ship no fonts."""
    available=set(QFontDatabase.families())
    choices=[family,'Cascadia Code','Cascadia Mono','Consolas','DejaVu Sans Mono','Liberation Mono']
    selected=next((name for name in choices if name and name in available),'monospace')
    font=QFont(selected,int(size));font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True);font.setWeight(QFont.Weight.Normal)
    return font


def blend(a,b,t):
    a,b=QColor(a),QColor(b);t=max(0.,min(1.,t))
    return QColor(*(round(x+(y-x)*t) for x,y in zip(a.getRgb(),b.getRgb())))


class Motion:
    def __init__(self,reduced=False,speed=1.):
        self.reduced=reduced;self.speed=max(.4,min(2.,float(speed)));self.active={};self._watched=set();self.economy=False;self.suspended=False;self.samples=deque(maxlen=360);self._last_frame=0.;self._slow=0;self._good=0;self.quality='auto';self.policy={}
    def enabled(self, name):
        if not self.policy.get(name,True):return False
        return bool(getattr(self,'effect_profiles',{}).get(name,{}).get('enabled',True))
    def configure(self, settings):
        from ..visual_settings import effects_for, glass_controls
        self.effect_profiles=effects_for(settings)
        self.intensity=max(0.,min(1.,float(settings.get('motion_intensity',65))/100.))
        self.performance=settings.get('motion_quality','auto')
        self.glass_enabled = bool(settings.get('glass_enabled', True))
        self.glass_density = max(.65, min(1., float(settings.get('glass_density', .82))))
        material=glass_controls(settings)
        self.window_tint=material['window_tint']
        self.dialog_blur=material['dialog_blur']
        self.high_contrast = bool(settings.get('high_contrast', False) or settings.get('theme','').startswith('High Contrast'))
        self.policy = {name: bool(settings.get(name, True)) for name in
                       ('aurora_enabled', 'palette_blur', 'soft_shadows', 'tab_animations', 'surface_animations', 'interaction_animations')}
        self.quality = settings.get('motion_quality', 'auto')
        self.economy = self.quality == 'economy'
        if self.economy or self.high_contrast:self.policy.update(palette_blur=False,soft_shadows=False)
        self.speed = max(.4, min(2., float(settings.get('motion_speed', 1.))))
        self.set_reduced(settings.get('reduced_motion', False) or self.high_contrast)
        for key,animation in list(self.active.items()):
            try:
                target=animation.targetObject();prop=bytes(animation.propertyName())
                if target and (not self.enabled(self.effect_name(target,prop)) or self.intensity<=0):
                    target.setProperty(prop.decode(),animation.endValue());animation.stop();animation.finished.emit()
            except RuntimeError:self.active.pop(key,None)
    def _destroyed(self,oid):
        self._watched.discard(oid)
        for key in tuple(self.active):
            if key[0]==oid:self.active.pop(key,None)
    def strength(self):
        """Decorative amplitude only. Text, hitboxes and model values stay opaque."""
        return 0. if self.reduced else max(0.,min(1.,getattr(self,'intensity',.65)))
    def effect_name(self,obj,prop):
        explicit=getattr(obj,'motion_effect',None)
        if isinstance(explicit,str):return explicit
        name=type(obj).__name__
        if name=='DockActivityButton':return 'dock_navigation' if prop==b'mark' else 'buttons'
        if name=='CommandDelegate':return 'palette_selection' if prop==b'focusProgress' else 'palette_results'
        if name=='TerminalCanvas':return 'terminal_cursor'
        if name=='ExecutionTrace':return 'microburst' if prop==b'resultFade' else 'execution_timeline'
        if name in ('Button','Switch','MotionSlider','MotionCombo'):return 'execution' if prop in (b'phase',b'resultProgress') else 'buttons'
        if name=='Tabs':return obj._reflow_effect if prop==b'reflow' else 'tab_animations'
        if name in ('SurfaceEffect','Dismissal','Reveal','PageEffect'):return 'surface_animations'
        if name=='FocusBorder':return 'aurora_enabled'
        if name in ('DockPreview','DockTarget','GlassDock'):return 'docking'
        if prop==b'errorGlow':return 'error_ripple'
        if prop==b'diagnosticFade':return 'diagnostics'
        if prop==b'focusFade':return 'code_focus'
        if prop==b'value' and name=='QScrollBar':return 'smooth_scroll'
        if name in ('Toast','ToastCard','Notifications'):return 'notifications'
        return 'interaction_animations'
    def animate(self,obj,prop,end,duration=160,curve=QEasingCurve.Type.OutCubic):
        effect=self.effect_name(obj,prop)
        profile=getattr(self,'effect_profiles',{}).get(effect)
        disabled=not self.enabled(effect)
        if profile:
            # Keep each engine's relative timing (opening vs closing) unless
            # explicitly customized; no changes to model values or input timing.
            from ..visual_settings import EFFECTS
            baseline=EFFECTS[effect]['duration']
            duration=round(duration*profile['duration']/max(1,baseline))
            curve=getattr(QEasingCurve.Type,profile['easing'],curve)
        if self.quality=='balanced':duration=min(duration,300)
        key=(id(obj),prop)
        old=self.active.pop(key,None)
        if old:
            try:old.stop();old.deleteLater()
            except RuntimeError:pass
        if obj.property(prop.decode()) == end:
            return None  # no decorative timeline for an unchanged state
        if disabled or not duration or getattr(self,'intensity',.65)<=0 or self.reduced or (self.economy and prop in (b'travel',b'resultProgress',b'reveal')):
            obj.setProperty(prop.decode(),end);return None
        if id(obj) not in self._watched:
            oid=id(obj);self._watched.add(oid);obj.destroyed.connect(lambda *_:self._destroyed(oid))
        animation=QPropertyAnimation(obj,prop,obj)
        animation.setStartValue(obj.property(prop.decode()));animation.setEndValue(end)
        animation.setDuration(max(1,round(duration/self.speed)));animation.setEasingCurve(curve)
        self.active[key]=animation
        def finished():
            if self.active.get(key) is animation:self.active.pop(key,None)
            animation.deleteLater()
        animation.finished.connect(finished);animation.valueChanged.connect(lambda *_:self.observe_frame())
        animation.start()
        if self.suspended:animation.pause()
        return animation
    def observe_frame(self,now=None):
        now=time.perf_counter() if now is None else now
        if not self._last_frame:self._last_frame=now;return
        dt=now-self._last_frame
        if dt<.003:return
        self._last_frame=now
        if .003<=dt<.2:
            self.samples.append(dt*1000)
            self._slow=self._slow+1 if dt>.04 else 0
            self._good=self._good+1 if dt<.025 else 0
            if self.quality in ('auto','balanced') and self._slow>=10:self.economy=True
            if self.quality in ('auto','balanced') and self._good>=120:self.economy=False
    def loop(self,obj,prop,start,end,duration=1150):
        a=self.animate(obj,prop,end,duration,QEasingCurve.Type.Linear)
        if a:
            a.stop();a.setStartValue(start);a.setLoopCount(-1);a.start()
            if self.suspended:a.pause()
        return a
    def cancel(self,obj,prop):
        a=self.active.pop((id(obj),prop),None)
        if a:
            try:a.stop();a.deleteLater()
            except RuntimeError:pass
    def suspend(self,value):
        self.suspended=bool(value)
        for a in list(self.active.values()):
            try:
                if self.suspended:a.pause()
                elif a.state()==QPropertyAnimation.State.Paused:a.resume()
            except RuntimeError:pass
    def set_reduced(self,value):
        self.reduced=bool(value)
        if self.reduced:
            for key,animation in list(self.active.items()):
                try:
                    target=animation.targetObject()
                    if target:target.setProperty(bytes(animation.propertyName()).decode(),animation.endValue())
                    animation.stop();animation.finished.emit();animation.deleteLater()
                except RuntimeError:pass
            self.active.clear()


class Button(QPushButton):
    def __init__(self,text='',glyph=None,tone=None,parent=None,motion=None,small=False):
        super().__init__(text,parent)
        self.glyph=glyph;self.tone=tone;self.motion=motion or Motion()
        self._hover=0.;self._press=0.;self._phase=0.;self._availability=1.;self._busy=False;self._spinner=None
        self._glyph_cache={}
        self.primary=False;self.flat=False;self.small=small;self.shortcut='';self._resultProgress=0.;self._success=True;self._result_serial=0
        self.renderer=QSvgRenderer(QByteArray(svg(glyph or 'code',C[tone] if tone else C['muted'])),self)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(30 if small else 38)
        if not text:self.setFixedWidth(32 if small else 38)
        self.pressed.connect(lambda:self.motion.animate(self,b'press',1.,80))
        self.released.connect(lambda:self.motion.animate(self,b'press',0.,140))
        self.setAccessibleName(text or glyph or 'Кнопка')
    def setText(self,text):
        super().setText(text)
        if text:self.setAccessibleName(text)
    def setToolTip(self,text):
        super().setToolTip(text)
        if not self.text():self.setAccessibleName(text.split(' · ')[0].split(' • ')[0])
    def getAvailability(self):return self._availability
    def setAvailability(self,value):self._availability=float(value);self.update()
    availability=Property(float,getAvailability,setAvailability)
    def changeEvent(self,event):
        if event.type()==QEvent.Type.EnabledChange and hasattr(self,'motion'):
            end=1. if self.isEnabled() else .33
            if self.isVisible() and self.motion.enabled('interaction_animations'):
                self.motion.animate(self,b'availability',end,160)
            else:
                self.motion.cancel(self,b'availability');self._availability=end
        super().changeEvent(event)
    def getHover(self):return self._hover
    def setHover(self,v):self._hover=v;self.update()
    hover=Property(float,getHover,setHover)
    def getPress(self):return self._press
    def setPress(self,v):self._press=v;self.update()
    press=Property(float,getPress,setPress)
    def getPhase(self):return self._phase
    def setPhase(self,v):self._phase=v;self.update()
    phase=Property(float,getPhase,setPhase)
    def getResultProgress(self):return self._resultProgress
    def setResultProgress(self,value):self._resultProgress=value;self.update()
    resultProgress=Property(float,getResultProgress,setResultProgress)
    def finish(self,success):
        self.set_busy(False);self._success=bool(success);self._resultProgress=1.
        self.motion.animate(self,b'resultProgress',0.,720);self.update()
    def set_busy(self,value):
        self._busy=bool(value);self.motion.cancel(self,b'phase');self._spinner=None
        if self._busy and self.isVisible():
            self.motion.cancel(self,b'resultProgress');self._resultProgress=0.
            self._spinner=self.motion.loop(self,b'phase',0.,360.,1150)
        self.update()
    def hideEvent(self,event):
        self.motion.cancel(self,b'phase');self._spinner=None
        super().hideEvent(event)
    def showEvent(self,event):
        if self._busy and not self.motion.reduced:self.set_busy(True)
        super().showEvent(event)
    def enterEvent(self,event):self.motion.animate(self,b'hover',1.);super().enterEvent(event)
    def leaveEvent(self,event):self.motion.animate(self,b'hover',0.);super().leaveEvent(event)
    def sizeHint(self):
        return QSize(max(32,self.fontMetrics().horizontalAdvance(self.text())+(49 if self.glyph else 24)+(self.fontMetrics().horizontalAdvance(self.shortcut)+18 if self.shortcut else 0)),30 if self.small else 38)
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.click();event.accept()
        else:super().keyPressEvent(event)
    def cached_glyph(self,name,color):
        key=(name,str(color))
        renderer=self._glyph_cache.get(key)
        if renderer is None:
            if len(self._glyph_cache)>=8:
                old=self._glyph_cache.pop(next(iter(self._glyph_cache)));old.deleteLater()
            renderer=QSvgRenderer(QByteArray(svg(name,color)),self)
            self._glyph_cache[key]=renderer
        return renderer
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setOpacity(self._availability)
        rect=QRectF(self.rect()).adjusted(1,1,-1,-1)
        offset=self._press*.65*self.motion.strength();rect.adjust(offset,offset,-offset,-offset)
        accent=C.get(self.tone,C['violet']);foreground=C.get(self.tone,C['white'])
        if self.primary:
            g=QLinearGradient(rect.topLeft(),rect.bottomRight());g.setColorAt(0,blend(T('button.fill'),T('glass.highlight'),self._hover*.35));g.setColorAt(1,blend(T('button.fill'),T('base.violet'),.15))
            p.setBrush(g);p.setPen(QPen(QColor(T('detail.b8efff')),1));foreground=T('button.text')
        else:
            amount=max(self._hover*.6,.55 if self.isChecked() else 0)
            p.setBrush(blend(C['panel'],C['hover'],amount))
            p.setPen(QPen(blend(C['line'],accent,.3 if self.tone else self._hover*.3),1))
            if self.flat and not (self._hover or self.isChecked() or self.hasFocus()):p.setPen(Qt.PenStyle.NoPen);p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect,9,9)
        if self._busy and self.motion.enabled('execution'):
            p.setPen(QPen(QColor(T('motion.timeline')),1.6))
            start=rect.left()+8;span=max(0.,rect.width()-16)
            if self.motion.reduced or self.motion.strength()==0:
                p.drawLine(QPointF(start,rect.bottom()-3),QPointF(start+span,rect.bottom()-3))
            else:
                t=self._phase/360.;width=max(6.,span*.23)
                left=start+(span-width)*(.5-.5*__import__('math').cos(t*6.2831853))
                p.drawLine(QPointF(left,rect.bottom()-3),QPointF(left+width,rect.bottom()-3))
        if self._resultProgress>.001:
            color=QColor(T('motion.spark') if self._success else T('motion.ripple'));color.setAlpha(round(80*self._resultProgress*self.motion.strength()))
            p.setBrush(color);p.setPen(Qt.PenStyle.NoPen);p.drawRoundedRect(rect,9,9)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(QPen(QColor(T('focus')),1.3));p.drawRoundedRect(rect.adjusted(2,2,-2,-2),6,6)
        x=12.
        if self.glyph:
            x=(self.width()-18)/2 if not self.text() else 11.
            if self._resultProgress>.4:
                self.cached_glyph('check' if self._success else 'close',foreground).render(p,QRectF(x,(self.height()-18)/2,18,18))
            elif self._busy:
                p.setPen(QPen(QColor(foreground),1.8));p.setBrush(Qt.BrushStyle.NoBrush);p.drawArc(QRectF(x+1,(self.height()-16)/2,16,16),int(self._phase*16),255*16)
            elif self.primary:
                self.cached_glyph(self.glyph,foreground).render(p,QRectF(x,(self.height()-18)/2,18,18))
            else:self.renderer.render(p,QRectF(x,(self.height()-18)/2,18,18))
            x+=26
        if self.text():
            p.setPen(QColor(foreground));p.setFont(self.font())
            reserve=self.fontMetrics().horizontalAdvance(self.shortcut)+18 if self.shortcut else 0
            p.drawText(QRectF(x,0,self.width()-x-9-reserve,self.height()),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,self.text())
            if self.shortcut:
                key=QRectF(self.width()-reserve-6,(self.height()-22)/2,reserve-3,22)
                p.setBrush(theme_rgba('detail.09141e', 30) if self.primary else QColor(T('detail.232c40')));p.setPen(Qt.PenStyle.NoPen);p.drawRoundedRect(key,4,4)
                font=self.font();font.setPointSizeF(max(8,font.pointSizeF()-1));p.setFont(font);p.setPen(QColor(foreground));p.drawText(key,Qt.AlignmentFlag.AlignCenter,self.shortcut)
        p.end()


class MotionSlider(QSlider):
    """A native keyboard-accessible slider with animated vector presentation."""
    def __init__(self,motion,parent=None):
        super().__init__(Qt.Orientation.Horizontal,parent);self.motion=motion;self._display=0.;self._hover=0.
        self.setMinimumHeight(34);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus);self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.valueChanged.connect(self._changed)
    def getDisplay(self):return self._display
    def setDisplay(self,v):self._display=v;self.update()
    displayValue=Property(float,getDisplay,setDisplay)
    def getHover(self):return self._hover
    def setHover(self,v):self._hover=v;self.update()
    hover=Property(float,getHover,setHover)
    def _changed(self,value):
        if self.isSliderDown():self.motion.cancel(self,b'displayValue');self.setDisplay(float(value))
        else:self.motion.animate(self,b'displayValue',float(value),150)
    def enterEvent(self,event):self.motion.animate(self,b'hover',1.,120);super().enterEvent(event)
    def leaveEvent(self,event):self.motion.animate(self,b'hover',0.,120);super().leaveEvent(event)
    def _value_at(self,x):
        ratio=max(0.,min(1.,(x-12)/max(1,self.width()-24)))
        if self.layoutDirection()==Qt.LayoutDirection.RightToLeft:ratio=1-ratio
        return round(self.minimum()+ratio*(self.maximum()-self.minimum()))
    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:return super().mousePressEvent(event)
        self.setFocus();self.setSliderDown(True);self.setValue(self._value_at(event.position().x()));event.accept()
    def mouseMoveEvent(self,event):
        if self.isSliderDown():self.setValue(self._value_at(event.position().x()));event.accept()
        else:super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self.isSliderDown():self.setValue(self._value_at(event.position().x()));self.setSliderDown(False);event.accept()
        else:super().mouseReleaseEvent(event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():p.setOpacity(.35)
        y=self.height()/2;left=12.;right=self.width()-12.;ratio=(self._display-self.minimum())/max(1,self.maximum()-self.minimum());ratio=max(0.,min(1.,ratio))
        if self.layoutDirection()==Qt.LayoutDirection.RightToLeft:ratio=1-ratio
        x=left+ratio*(right-left);p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(T('detail.283248')));p.drawRoundedRect(QRectF(left,y-3,right-left,6),3,3)
        g=QLinearGradient(left,y,right,y);g.setColorAt(0,QColor(C['cyan']));g.setColorAt(1,QColor(C['pink']));p.setBrush(g);p.drawRoundedRect(QRectF(left,y-3,max(0,x-left),6),3,3)
        glow=QColor(C['cyan']);glow.setAlpha(round(30+35*self._hover));p.setBrush(glow);p.drawEllipse(QPointF(x,y),11+2*self._hover,11+2*self._hover)
        p.setBrush(QColor(C['white']));p.setPen(QPen(QColor(C['cyan']),1.4));p.drawEllipse(QPointF(x,y),6,6)
        if self.hasFocus():p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(QPen(QColor(C['cyan']),1,Qt.PenStyle.DotLine));p.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1),6,6)
        p.end()


class Brand(QWidget):
    """The user's selected artwork, not an approximate redraw."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setFixedSize(36,36)
        from pathlib import Path
        from PySide6.QtGui import QPixmap
        self.artwork=QPixmap(str(Path(__file__).resolve().parents[2]/'assets'/'approved-icon.png'))
        self.setAccessibleName('ExpertIDLE · аксолотль и символ кода')
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRectF(self.rect()),self.artwork,QRectF(self.artwork.rect()));painter.end()


def app_icon():
    from pathlib import Path
    root=Path(__file__).resolve().parents[2]/'assets'
    value=QIcon()
    for size in (16,20,24,32,40,48,64,128,256,512):
        value.addFile(str(root/f'ExpertIDLE-{size}.png'),QSize(size,size))
    return value


class ElidedLabel(QLabel):
    """Keep full path/tooltip while allowing the editor to shrink gracefully."""
    def __init__(self,text='',parent=None):
        super().__init__(text,parent)
        self.setMinimumWidth(24)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self.font());p.setPen(QColor(C['muted']))
        r=self.contentsRect().adjusted(2,0,-2,0)
        text=self.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideMiddle,max(0,r.width()))
        p.drawText(r,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text);p.end()


class VectorMark(QWidget):
    """Draw at the current device pixel ratio, including after monitor changes."""
    def __init__(self, glyph, color=C['violet'], size=18, parent=None):
        super().__init__(parent); self.setFixedSize(size, size);self.glyph=glyph
        self.renderer = QSvgRenderer(QByteArray(svg(glyph, color)), self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    def paintEvent(self, event):
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.renderer.render(painter, QRectF(self.rect())); painter.end()


class DockHeader(QWidget):
    """Custom title, while Qt retains native dragging/docking behavior."""
    def __init__(self,dock,glyph,motion):
        super().__init__(dock);self.dock=dock;self.motion=motion;self._drag_origin=None;self.setFixedHeight(42)
        row=QHBoxLayout(self);row.setContentsMargins(12,3,7,3);row.setSpacing(8)
        mark=VectorMark(glyph,C['violet'],18,self);row.addWidget(mark)
        self.title=QLabel(dock.windowTitle());theme_styles(self.title, lambda: TSS('color:#D7DCEF;font-weight:600;'));row.addWidget(self.title,1)
        more=Button('',glyph='dots',small=True,motion=motion);more.flat=True;more.setToolTip('Действия с панелью')
        more.clicked.connect(self.menu);row.addWidget(more)
        close=Button('',glyph='close',small=True,motion=motion);close.flat=True;close.setToolTip('Скрыть панель');close.clicked.connect(dock.hide);row.addWidget(close)
    def menu(self):
        from .feedback import MotionMenu
        menu=MotionMenu(self,motion=self.motion)
        detach=menu.addAction('Закрепить панель' if self.dock.isFloating() else 'Открыть в отдельном окне')
        hide=menu.addAction('Скрыть панель')
        action=menu.exec(self.mapToGlobal(self.rect().bottomRight()))
        if action is detach:self.dock.setFloating(not self.dock.isFloating())
        elif action is hide:self.dock.hide()
    def controller(self):
        root=self.dock.parentWidget()
        return getattr(root,'dock_drag',None)
    def mousePressEvent(self,event):
        controller=self.controller()
        if controller and event.button()==Qt.MouseButton.LeftButton:
            controller.begin(self.dock,self,event.globalPosition().toPoint());event.accept()
        else:event.ignore()
    def mouseMoveEvent(self,event):
        controller=self.controller()
        if controller and controller.drag:controller.move(event.globalPosition().toPoint());event.accept()
        else:event.ignore()
    def mouseReleaseEvent(self,event):
        controller=self.controller()
        if controller and controller.drag:controller.release(event.globalPosition().toPoint());event.accept()
        else:event.ignore()
    def mouseDoubleClickEvent(self,event):
        controller=self.controller()
        if controller:controller.cancel()
        self.dock.setFloating(not self.dock.isFloating());event.accept()
    def paintEvent(self,event):
        from .materials import enabled,color
        p=QPainter(self);g=QLinearGradient(0,0,self.width(),self.height())
        a=130 if enabled(self.motion) else 255
        g.setColorAt(0,color(T('detail.26384c'),a));g.setColorAt(1,color(T('detail.252039'),a))
        p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(Qt.PenStyle.NoPen);p.setBrush(g)
        path=QPainterPath();path.setFillRule(Qt.FillRule.WindingFill);path.addRoundedRect(QRectF(self.rect()),11,11);path.addRect(QRectF(0,12,self.width(),self.height()-12));p.drawPath(path)
        p.setPen(QColor(T('detail.293249')));p.drawLine(12,self.height()-1,self.width()-12,self.height()-1);p.end()


class FocusBorder(QWidget):
    """Finite aurora sweep; only the narrow edge is invalidated, never the code."""
    def __init__(self,host,motion):
        super().__init__(host);self.host=host;self.motion=motion;self._amount=0.;self._travel=0.;self._active=False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(host.rect());host.installEventFilter(self);self.raise_();self.show()
    def edge_update(self):
        from PySide6.QtGui import QRegion
        self.update(QRegion(self.rect()).subtracted(QRegion(self.rect().adjusted(7,7,-7,-7))))
    def getAmount(self):return self._amount
    def setAmount(self,v):self._amount=v;self.edge_update()
    amount=Property(float,getAmount,setAmount)
    def getTravel(self):return self._travel
    def setTravel(self,v):self._travel=v;self.edge_update()
    travel=Property(float,getTravel,setTravel)
    def activate(self,on):
        if self._active==bool(on):return
        self._active=bool(on)
        self.motion.animate(self,b'amount',1. if on else 0.,210)
        if on and self.motion.enabled('aurora_enabled'):
            self._travel=0.;self.motion.animate(self,b'travel',1.,650)
    def eventFilter(self,obj,event):
        if obj is self.host and event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            self.setGeometry(self.host.rect());self.raise_()
        if obj is self.host and event.type()==QEvent.Type.Hide:
            self.motion.cancel(self,b'travel');self.motion.cancel(self,b'amount')
        return False
    def paintEvent(self,event):
        if self._amount<.001:return
        from PySide6.QtGui import QConicalGradient
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect()).adjusted(2,2,-2,-2)
        gradient=QConicalGradient(rect.center(),230-self._travel*170)
        for pos,key in ((0,'cyan'),(.28,'violet'),(.55,'pink'),(.8,'violet'),(1,'cyan')):
            gradient.setColorAt(pos,QColor(T('motion.trail') if key=='cyan' else T('motion.aurora_end') if key=='pink' else C[key]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.motion.enabled('aurora_enabled') and not self.motion.economy:
            for width,opacity in ((6,.025),(4,.045)):
                painter.setOpacity(opacity*self._amount*self.motion.strength());painter.setPen(QPen(gradient,width));painter.drawRoundedRect(rect,11,11)
        painter.setOpacity(self._amount*(.35+.35*self.motion.strength()))
        painter.setPen(QPen(gradient if self.motion.enabled('aurora_enabled') else QColor(T('focus')),1.15))
        painter.drawRoundedRect(rect,11,11);painter.end()


class TabDismissal(QWidget):
    """A short vector transition that can also survive switching to Welcome."""
    motion_effect='tab_close'

    def __init__(self,host,bar,entry,geometry):
        super().__init__(host)
        self.bar=bar;self.entry=entry;self._progress=0.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(geometry)

    def start(self):
        self.show();self.raise_()
        animation=self.bar.motion.animate(self,b'progress',1.,280)
        if animation:animation.finished.connect(self.finish)
        else:self.finish()

    def getProgress(self):return self._progress
    def setProgress(self,value):self._progress=value;self.update()
    progress=Property(float,getProgress,setProgress)

    def finish(self):
        if self.bar._dismissal is not self:return
        self.bar._dismissal=None
        self.bar.motion.cancel(self,b'progress')
        self.hide();self.deleteLater()

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r=QRectF(self.entry['rect'])
        offset=14*self._progress*(2.-self._progress)
        r.translate(0,-offset)
        self.bar.draw_tab(painter,self.entry,r,self.entry['selected'],1.-self._progress,departing=True)
        painter.end()


class Tabs(QTabBar):
    """Live vector tabs: animate geometry, never screenshots of file labels."""
    def __init__(self,motion,parent=None):
        super().__init__(parent);self.motion=motion;self._activation=1.;self._hover_identity=None
        self._hover_alpha=0.;self._hover_target=None;self._reflow=1.;self._entries=[];self._serial=0
        self._reflow_effect='tab_animations';self._opening_identity=None;self._dismissal=None
        self._move_capture=None;self._press_point=None;self._drag_identity=None;self._drag_offset=0.;self._drag_x=None
        self.setMovable(True);self.setExpanding(False);self.setDrawBase(False);self.setMouseTracking(True)
        self.setElideMode(Qt.TextElideMode.ElideMiddle);self.setUsesScrollButtons(True)
        self.currentChanged.connect(self.change);self.tabMoved.connect(self._after_move)
    def identity(self,index):return self.tabData(index) or self.tabText(index)
    def getActivation(self):return self._activation
    def setActivation(self,value):self._activation=value;self.update()
    activation=Property(float,getActivation,setActivation)
    def getHoverAlpha(self):return self._hover_alpha
    def setHoverAlpha(self,value):self._hover_alpha=value;self.update()
    hoverAlpha=Property(float,getHoverAlpha,setHoverAlpha)
    def getReflow(self):return self._reflow
    def setReflow(self,value):
        self._reflow=value;self.position_buttons();self.update()
    reflow=Property(float,getReflow,setReflow)
    def tabSizeHint(self,index):
        text=self.tabText(index).lstrip('●◇ ')
        return QSize(min(250,max(152,self.fontMetrics().horizontalAdvance(text)+76)),42)
    def minimumTabSizeHint(self,index):return QSize(152,42)
    def visual_rect(self,identity,index):
        target=QRectF(self.tabRect(index))
        t=self._reflow
        if self._reflow_effect=='tab_close':
            t=max(0.,(t-.23)/.77)
        for entry in self._entries:
            if entry['identity']==identity:
                old=entry['rect']
                target=QRectF(old.x()+(target.x()-old.x())*t,old.y()+(target.y()-old.y())*t,
                              old.width()+(target.width()-old.width())*t,target.height())
                break
        if identity==self._opening_identity:
            target.translate(0,7*(1.-self._reflow))
        if identity==self._drag_identity and self._drag_x is not None:
            target.moveLeft(self._drag_x)
        return target
    def capture_geometry(self):
        return [{'identity':self.identity(i),'rect':self.visual_rect(self.identity(i),i),
                 'text':self.tabText(i),'icon':self.tabIcon(i),'selected':i==self.currentIndex(),
                 'hover':self._hover_alpha if self.identity(i)==self._hover_identity else 0.,
                 'activation':self._activation}
                for i in range(self.count())]
    def position_buttons(self):
        for index in range(self.count()):
            rect=self.visual_rect(self.identity(index),index)
            for side in (QTabBar.ButtonPosition.RightSide,QTabBar.ButtonPosition.LeftSide):
                button=self.tabButton(index,side)
                if button is not None:
                    x=rect.right()-button.width()-6 if side==QTabBar.ButtonPosition.RightSide else rect.left()+6
                    button.move(round(x),round(rect.center().y()-button.height()/2))
    def motion_allowed(self,effect):
        profile=getattr(self.motion,'effect_profiles',{}).get(effect,{})
        return (self.isVisible() and not self.motion.suspended and self.motion.strength()>0
                and self.motion.enabled(effect) and profile.get('duration',1)>0)

    def dismiss_tab(self,host,index,entries):
        if self._dismissal:self._dismissal.finish()
        if not self.motion_allowed('tab_close'):return
        entry=dict(entries[index])
        clip=self.rect().intersected(entry['rect'].toAlignedRect())
        for button in self.findChildren(QToolButton,options=Qt.FindChildOption.FindDirectChildrenOnly):
            if button.isVisible() and clip.intersects(button.geometry()):
                clip.setRight(button.x()-1)
        if clip.isEmpty():return
        entry['rect']=entry['rect'].translated(-clip.x(),-clip.y())
        area=QRect(self.mapTo(host,clip.topLeft()),clip.size())
        self._dismissal=TabDismissal(host,self,entry,area)
        self.motion.cancel(self,b'hoverAlpha')
        self.setHoverAlpha(0.)
        self._hover_identity=None;self._hover_target=None
        return self._dismissal

    def begin_reflow(self,entries,effect='tab_animations',opening=None):
        self._serial+=1;serial=self._serial;self.motion.cancel(self,b'reflow')
        def finish():
            if serial!=self._serial:return
            self._entries=[];self._opening_identity=None;self.setReflow(1.)
        if not self.motion_allowed(effect):
            finish();return
        self._reflow_effect=effect;self._opening_identity=opening
        self._entries=entries;self.setReflow(0.)
        duration={'tab_animations':200,'tab_open':210,'tab_close':280}[effect]
        animation=self.motion.animate(self,b'reflow',1.,duration)
        if animation:animation.finished.connect(finish)
        else:finish()
    def moveTab(self,source,destination):
        if source==destination:return
        self._move_capture=self.capture_geometry();super().moveTab(source,destination)
    def _after_move(self,source,destination):
        entries=self._move_capture;self._move_capture=None
        if entries:self.begin_reflow(entries)
    def visible_index_at(self,position):
        # Match paint stacking, not the native layout's already-final geometry.
        if self._drag_identity is not None and self._drag_x is not None:
            for index in range(self.count()):
                if self.identity(index)==self._drag_identity and self.visual_rect(self.identity(index),index).contains(position):return index
        for index in range(self.count()-1,-1,-1):
            if self.visual_rect(self.identity(index),index).contains(position):return index
        return -1
    def mousePressEvent(self,event):
        position=event.position();index=self.visible_index_at(position)
        visible=QRectF(self.visual_rect(self.identity(index),index)) if index>=0 else QRectF()
        forwarded=event
        if self._reflow<1. and index>=0:
            # Resolve the visible identity before finishing the interrupted
            # reflow. The real Qt press targets that same native tab. No delay
            # or ignored click while a decorative transition is running.
            from PySide6.QtGui import QMouseEvent
            self._serial+=1;self.motion.cancel(self,b'reflow')
            self._entries=[];self._opening_identity=None;self.setReflow(1.)
            target=QRectF(self.tabRect(index))
            local=QPointF(target.x()+max(1.,min(target.width()-1.,position.x()-visible.x())),position.y())
            forwarded=QMouseEvent(event.type(),local,event.globalPosition(),event.button(),event.buttons(),event.modifiers())
        self._move_capture=self.capture_geometry();self._press_point=position.toPoint()
        if event.button()==Qt.MouseButton.LeftButton and index>=0:
            self._drag_identity=self.identity(index);self._drag_offset=position.x()-visible.left()
        super().mousePressEvent(forwarded)
    def mouseMoveEvent(self,event):
        index=self.visible_index_at(event.position())
        identity=self.identity(index) if index>=0 else None
        if identity!=self._hover_target:
            if identity is None:self.clear_hover()
            else:
                self._hover_target=identity;self._hover_identity=identity
                self.motion.animate(self,b'hoverAlpha',1.,120)
        if event.buttons()&Qt.MouseButton.LeftButton and self._drag_identity is not None and self._press_point is not None:
            if (event.position().toPoint()-self._press_point).manhattanLength()>=QApplication.startDragDistance():
                self._move_capture=self.capture_geometry()
                self._drag_x=event.position().x()-self._drag_offset
        super().mouseMoveEvent(event);self.position_buttons();self.update()
    def mouseReleaseEvent(self,event):
        entries=self.capture_geometry() if self._drag_x is not None else None
        super().mouseReleaseEvent(event)
        self._drag_identity=None;self._drag_x=None;self._press_point=None;self._move_capture=None
        if entries:self.begin_reflow(entries)
        self.position_buttons();self.update()
    def leaveEvent(self,event):
        self.clear_hover();super().leaveEvent(event)
    def clear_hover(self):
        if self._hover_target is None:return
        self._hover_target=None
        animation=self.motion.animate(self,b'hoverAlpha',0.,120)
        if animation:animation.finished.connect(self._forget_hover)
        else:self._forget_hover()
    def _forget_hover(self):
        if self._hover_alpha==0.:self._hover_identity=None
    def change(self,index):
        self.setActivation(0. if index>=0 and self.motion_allowed('tab_animations') else 1.)
        self.motion.animate(self,b'activation',1.,200)
    def resizeEvent(self,event):
        super().resizeEvent(event);self.position_buttons()
    def hideEvent(self,event):
        for prop in (b'reflow',b'activation',b'hoverAlpha'):self.motion.cancel(self,prop)
        self._entries=[];self._opening_identity=None;self._hover_identity=None;self._hover_target=None
        self._hover_alpha=0.;self._activation=1.;self._reflow=1.;super().hideEvent(event)
    def draw_tab(self,painter,entry,rect,selected,opacity=1.,*,departing=False):
        painter.save();painter.setOpacity(opacity);painter.setClipRect(rect,Qt.ClipOperation.IntersectClip)
        text=entry['text']
        hover=entry.get('hover',0.)
        if hover>.001:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme_rgba('detail.8cb5d8',round(27*hover)))
            painter.drawRoundedRect(rect.adjusted(3,4,-3,-3),7,7)
        if selected:
            gradient=QLinearGradient(rect.topLeft(),rect.bottomRight())
            gradient.setColorAt(0,theme_rgba('detail.39536a',225))
            gradient.setColorAt(1,theme_rgba('detail.392c4d',220))
            plate=rect.adjusted(2,3,-2,-2)
            painter.setPen(QPen(QColor(T('detail.62718d')),1));painter.setBrush(gradient)
            painter.drawRoundedRect(plate,8,8)
            activation=entry.get('activation',self._activation)
            edge=QRectF(plate.center().x(),plate.bottom()-1.,0.,1.5)
            spread=max(0.,plate.width()*.5-10)*(.60+.40*activation)
            edge.adjust(-spread,0,spread,0)
            shine=QLinearGradient(edge.topLeft(),edge.topRight())
            for position,key in ((0.,'cyan'),(.62,'violet'),(1.,'pink')):
                shade=QColor(C[key]);shade.setAlpha(round(135+105*activation));shine.setColorAt(position,shade)
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(shine);painter.drawRoundedRect(edge,1,1)
        entry['icon'].paint(painter,round(rect.x()+13),round(rect.y()+13),17,17)
        text_rect=rect.adjusted(39,0,-34,0)
        painter.setPen(QColor(C['white'] if selected else C['muted']));painter.setFont(self.font())
        painter.drawText(text_rect,Qt.AlignmentFlag.AlignVCenter,self.fontMetrics().elidedText(text.lstrip('●◇ '),Qt.TextElideMode.ElideMiddle,max(1,int(text_rect.width()))))
        if text.startswith('●'):
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(C['pink']));painter.drawEllipse(QPointF(rect.right()-36,rect.center().y()),2.6,2.6)
        elif text.startswith('◇'):
            icon('pin',C['violet']).paint(painter,round(rect.right()-43),round(rect.center().y()-6),12,12)
        if departing:
            icon('close',C['white']).paint(painter,round(rect.right()-26),round(rect.center().y()-9),18,18)
        painter.restore()
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        dragged=None
        for index in range(self.count()):
            identity=self.identity(index);entry={'text':self.tabText(index),'icon':self.tabIcon(index)}
            rect=self.visual_rect(identity,index)
            if not rect.intersects(QRectF(event.rect())):continue
            if identity==self._hover_identity and self._drag_x is None:
                entry['hover']=self._hover_alpha
            if identity==self._drag_identity and self._drag_x is not None:dragged=(entry,rect);continue
            opacity=.4+.6*self._reflow if identity==self._opening_identity else 1.
            self.draw_tab(painter,entry,rect,index==self.currentIndex(),opacity)
        if dragged:self.draw_tab(painter,*dragged,True)
        painter.end()

class Switch(QCheckBox):
    """Keyboard-accessible QCheckBox, with an animated but optional thumb."""
    def __init__(self,text='',motion=None,parent=None):
        super().__init__(text,parent);self.motion=motion or Motion();self._position=0.;self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(34);self.toggled.connect(lambda on:self.motion.animate(self,b'position',1. if on else 0.,150))
    def getPosition(self):return self._position
    def setPosition(self,v):self._position=v;self.update()
    position=Property(float,getPosition,setPosition)
    def sizeHint(self):return QSize(self.fontMetrics().horizontalAdvance(self.text())+62,34)
    def hitButton(self,pos):return self.rect().contains(pos)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track=QRectF(1,(self.height()-20)/2,36,20)
        p.setBrush(blend(T('base.line'),T('base.cyan'),self._position));p.setPen(Qt.PenStyle.NoPen);p.drawRoundedRect(track,10,10)
        p.setBrush(blend(T('detail.b7bdd3'),T('detail.10212d'),self._position));p.drawEllipse(QRectF(track.x()+3+self._position*16,track.y()+3,14,14))
        p.setPen(QColor(C['white']));p.setFont(self.font());p.drawText(QRectF(48,0,self.width()-48,self.height()),Qt.AlignmentFlag.AlignVCenter,self.text())
        if self.hasFocus():p.setPen(QPen(QColor(C['cyan']),1));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(track.adjusted(-1,-2,2,2),12,12)
        p.end()


STYLE = """
QMainWindow, QDialog { background: #090B12; color: #F3F5FF; }
QWidget { color: #F3F5FF; }
QMenuBar { background: #11131F; padding: 4px 12px; color: #ACB2CD; border-bottom:1px solid #25293C; }
QMenuBar::item { padding:4px 10px; }
QMenuBar::item:selected, QMenu::item:selected { background: #292C44; color: #F3F5FF; border-radius: 5px; }
QMenu { background: #1B1E2F; border: 1px solid #41435F; padding: 6px; }
QMenu::item { padding: 8px 28px 8px 14px; }
QMenu::separator { height:1px; background:#30354B; margin:5px; }
QToolTip { color:#F3F5FF; background:#252A40; border:1px solid #484C68; padding:7px; }
QToolBar { background:#11131F; border:0; spacing:3px; }
QToolBar#activity_bar { background:#11131F; border-right:1px solid #292D42; padding:0; }
QFrame#topbar { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #1C1B2D,stop:1 #141824); border-bottom:1px solid #30354B; }
QLabel#subtitle { color:#ACB2CD; font-size:11px; }
QLabel#section { color:#ACB2CD; font-size:11px; font-weight:600; padding:6px 2px; }
QLabel#breadcrumb { color:#8F9AB8; padding:6px 12px; font-size:11px; }
QLabel#recovery { color:#707A98; font-size:10px; padding:0 10px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background:#111420; border:1px solid #363C55; border-radius:6px; padding:7px 9px; selection-background-color:#3E4D69; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border:1px solid #79DFFF; }
QComboBox::drop-down { border:0; width:20px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width:20px; }
QPlainTextEdit, QTextEdit { background:#111521; border:0; selection-background-color:#3A4764; }
QPlainTextEdit#console_input { background:#141C2A; border:1px solid #34465C; border-radius:8px; padding:4px; }
QPlainTextEdit#console_input:focus { border-color:#79DFFF; }
QPlainTextEdit#console_output { background:#111521; }
QLabel#shell_state {color:#79DFFF; background:#152831; border:1px solid #2A4855;border-radius:7px;padding:2px 7px;font-size:11px;}
QLabel#shell_state[running="true"] {color:#C8B6FF;background:#252338;border-color:#49405F;}
QWidget#panel_content {background:#111521;border-bottom-left-radius:11px;border-bottom-right-radius:11px;}
QTreeWidget, QTreeView, QListWidget { background:#111521; border:0; outline:0; alternate-background-color:#171A29; }
QTreeView::item, QTreeWidget::item { min-height:28px; padding:2px 4px; }
QListWidget::item { min-height:30px; padding:3px 9px; }
QTreeView::item:selected, QListWidget::item:selected { background:#2B2C46; color:#F3F5FF; border-radius:4px; }
QTreeView::item:hover, QListWidget::item:hover { background:#202438; }
QHeaderView::section { background:#191C2C; border:0; color:#8F9AB8; padding:8px 5px; font-size:11px; }
QTabWidget::pane { background:#111521; border:0; top:0; }
QTabBar { background:#11131F; }
QTabBar::tab { background:#171A29; color:#ACB2CD; padding:10px 15px; min-height:18px; margin:1px 1px 0 1px; border:0; border-radius:5px; }
QTabBar::tab:selected { background:#2B2A42; color:#F3F5FF; border-bottom:2px solid #C8B6FF; }
QTabBar::tab:hover { background:#24273B; }
QMainWindow > QTabBar::tab {padding:8px 8px;min-height:17px;border-radius:6px;margin:2px 2px 1px 0;}
QTabBar QToolButton { background:#252A40; color:#F3F5FF; border:0; }
QDockWidget { color:#ACB2CD; font-size:12px; border:0; }
QMainWindow::separator { background:#090B12; width:10px; height:10px; }
QMainWindow::separator:hover { background:#4D5577; }
QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar::handle:vertical { background:#393F59; min-height:28px; border-radius:3px; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background:#616B90; }
QScrollBar:horizontal { background:transparent; height:10px; margin:2px; }
QScrollBar::handle:horizontal { background:#393F59; min-width:28px; border-radius:3px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:none; }
QStatusBar { background:#0E121C; border-top:1px solid #30354B; color:#ACB2CD; padding:3px 10px; }
QStatusBar::item { border:0; }
QStatusBar QLabel { color:#ACB2CD; font-size:11px; }
QSplitter::handle { background:#090B12; }
QPushButton { background:#1B1E2F; border:1px solid #41465E; border-radius:6px; padding:7px 13px; }
QPushButton:hover { background:#292D44; border-color:#79DFFF; }
QPushButton:disabled { color:#707A98; }
QCheckBox { spacing:9px; padding:4px; }
QCheckBox::indicator { width:16px; height:16px; border:1px solid #66718D; border-radius:4px; background:#131521; }
QCheckBox::indicator:checked { background:#79DFFF; border-color:#79DFFF; }
QFrame#setting_card {background:#141B29;border:1px solid #28364C;border-radius:10px;}
QScrollArea {background:transparent;border:0;}
QGroupBox { border:1px solid #30354B; border-radius:8px; margin-top:17px; padding-top:10px; }
QGroupBox::title { color:#C8B6FF; subcontrol-origin:margin; left:10px; }
"""


def apply_style(app):
    app.setStyle('Fusion')
    from PySide6.QtCore import QTranslator,QLibraryInfo
    if not hasattr(app,'_expertidle_translator'):
        translator=QTranslator(app)
        if translator.load('qtbase_ru',QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(translator);app._expertidle_translator=translator
    available=set(QFontDatabase.families())
    family=next((x for x in ('Segoe UI','Inter','Noto Sans','DejaVu Sans') if x in available),'sans-serif')
    font=QFont(family,10);font.setWeight(QFont.Weight.Normal);app.setFont(font)
    theme_styles(app, lambda: TSS(STYLE)+f"""
    QRadioButton {{spacing:8px;padding:5px;}}
    QRadioButton::indicator {{width:14px;height:14px;border:1px solid {T('base.faint')};border-radius:7px;background:{T('base.panel')};}}
    QRadioButton::indicator:checked {{border:4px solid {T('base.cyan')};background:{T('base.panel')};}}
    QDialog {{background:{T('dialog.background')};}}
    QMenu {{background:{T('popup.background')};}}
    QToolTip {{background:{T('tooltip.background')};}}
    QScrollBar::handle:vertical,QScrollBar::handle:horizontal {{background:{T('scroll.thumb')};}}
    QScrollBar::handle:vertical:hover,QScrollBar::handle:horizontal:hover {{background:{T('scroll.hover')};}}
    QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus {{border-color:{T('focus')};}}
    """)
    from PySide6.QtGui import QPalette
    palette=app.palette()
    for role,key in [(QPalette.ColorRole.Window,'bg'),(QPalette.ColorRole.WindowText,'white'),(QPalette.ColorRole.Base,'panel'),(QPalette.ColorRole.Text,'white'),(QPalette.ColorRole.Button,'raised'),(QPalette.ColorRole.ButtonText,'white')]:palette.setColor(role,QColor(C[key]))
    palette.setColor(QPalette.ColorRole.Highlight,QColor(T('detail.3a4764')));palette.setColor(QPalette.ColorRole.HighlightedText,QColor(C['white']))
    palette.setColor(QPalette.ColorRole.PlaceholderText,QColor(C['faint']))
    for role in (QPalette.ColorRole.Light,QPalette.ColorRole.Midlight):palette.setColor(role,QColor(C['line']))
    for role in (QPalette.ColorRole.Dark,QPalette.ColorRole.Shadow):palette.setColor(role,QColor(C['bg']))
    app.setPalette(palette)


def contrast_style(enabled):
    if not enabled:return ''
    return TSS('QLabel#subtitle,QLabel#section,QStatusBar QLabel {color:#DCE3F8;}\nQLineEdit,QSpinBox,QDoubleSpinBox,QComboBox {border:1px solid #8097B5;}\nQFrame#topbar {border-bottom:1px solid #8097B5;}\nQHeaderView::section {color:#DCE3F8;}\nQMainWindow::separator {background:#35465A;}\nQMenu {border:1px solid #8097B5;}')
