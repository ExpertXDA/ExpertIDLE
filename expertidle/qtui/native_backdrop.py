"""Per-window DWM lifetime and raster alpha, without frameless-window hacks."""
from __future__ import annotations
from .theme_runtime import T, TSS, theme_styles, theme_rgba
import ctypes
import logging
import os
import weakref
from PySide6.QtCore import Qt, QObject, QEvent, QTimer, QAbstractNativeEventFilter
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import QApplication, QWidget
from ..native_windows import BackdropBackend, BackdropResult, choose_backdrop


class NativeMessages(QAbstractNativeEventFilter):
    def __init__(self, controller):
        super().__init__(); self.controller = weakref.ref(controller)
    def nativeEventFilter(self, kind, pointer):
        if os.name == 'nt':
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(pointer))
            # Theme, system settings, DWM restart, DPI and power-policy changes.
            if msg.message in (0x001A, 0x031A, 0x031E, 0x02E0, 0x0218):
                controller = self.controller()
                if controller is not None and int(msg.hWnd or 0) == controller.hwnd:
                    controller._last_signature=None;controller.schedule()
        return False, 0


class NativeBackdrop(QObject):
    def __init__(self, widget, settings=None, backend=None, *, pixel_alpha=False):
        super().__init__(widget)
        self.widget = widget; self.settings = dict(settings or {}); self.backend = backend or BackdropBackend()
        self.hwnd = 0; self.result = BackdropResult(self.settings.get('windows_backdrop', 'auto'))
        self.closed = False; self.prepared = False; self._applying = False
        self.pixel_alpha = pixel_alpha
        self._preparing = False; self._last_signature=None; self._base_palette = QPalette(widget.palette())
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(0); self.timer.timeout.connect(self.apply)
        widget.setProperty('nativeBackdropActive', False)
        widget.installEventFilter(self)
        self.filter = NativeMessages(self)
        self.native = os.name == 'nt' and QApplication.platformName() == 'windows'
        if self.native:
            QApplication.instance().installNativeEventFilter(self.filter)
            self.prepare_surface()
        if widget.isVisible():self.schedule()

    def prepare_surface(self):
        """Alpha backing stores belong to top-level windows, never dock children.

        A QDockWidget switches topology when it is detached/redocked. Leaving
        WA_TranslucentBackground/WA_NoSystemBackground on a child suppresses
        background propagation and lets stale pixels survive partial repaints.
        Do not request a child HWND while checking this invariant.
        """
        if self._preparing or self.closed:
            return
        self._preparing = True
        try:
            if not self.widget.isWindow():
                if self.prepared:
                    self.widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
                    self.widget.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
                    self.widget.setPalette(self._base_palette)
                    self.prepared = False
                self.widget.setProperty('nativeBackdropActive', False)
                return
            if not self.native or self.prepared:
                return
            if self.pixel_alpha or self.backend.capabilities().build >= 22621:
                # The workspace needs an actual ARGB backing store before Qt
                # creates the HWND. System materials use it in non-layered mode.
                self.widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, self.pixel_alpha)
                self.widget.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
                self.widget.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
                self.widget.setAutoFillBackground(False)
                palette = QPalette(self._base_palette)
                palette.setColor(QPalette.ColorRole.Window, theme_rgba('detail.000000', 0))
                self.widget.setPalette(palette)
                self.prepared = True
        finally:
            self._preparing = False

    def configure(self, settings):
        self.settings = dict(settings); self._last_signature=None; self.schedule()

    def schedule(self):
        if not self.closed and not self._applying and not self.timer.isActive():self.timer.start()

    def apply_material(self, requested):
        glass = self.settings.get('glass_enabled', True)
        high_contrast = self.settings.get('high_contrast', False) or self.settings.get('theme', '').startswith('High Contrast')
        api = self.backend.api
        if self.pixel_alpha and api is not None:
            transparent = requested in ('auto', 'transparent')
            if transparent:
                effective, reason = choose_backdrop('transparent', self.backend.capabilities(),
                                                     glass=glass, high_contrast=high_contrast)
                if os.environ.get('EXPERTIDLE_NO_SYSTEM_GLASS') == '1':
                    effective, reason = 'off', 'disabled_by_environment'
                self.backend.clear(self.hwnd)
                alpha = effective == 'transparent'
                if not api.set_layered(self.hwnd, alpha):
                    return BackdropResult(requested, status='FAILED', reason='window_style_rejected', hwnd=self.hwnd)
                return BackdropResult(requested, effective, 'APPLIED' if alpha else 'DISABLED',
                                      reason=reason, hwnd=self.hwnd)
            api.set_layered(self.hwnd, False)
        # A floating panel or updater has no layered material selection.
        return self.backend.apply(self.hwnd, 'off' if requested == 'transparent' else requested,
                                  glass=glass, high_contrast=high_contrast)

    def apply(self):
        if self.closed or self._applying:return
        self._applying = True
        try:
            self.prepare_surface()
            if self.native and not self.widget.isWindow():
                # Docked widgets must not create child HWNDs or modify the parent.
                self.backend.clear(self.hwnd); self.hwnd = 0;self._last_signature=None
                self.result = BackdropResult(self.settings.get('windows_backdrop', 'auto'), status='DISABLED', reason='docked_widget')
            elif self.native:
                self.hwnd = int(self.widget.winId())
                api = self.backend.api
                if api is not None and getattr(self.widget, 'main_chrome', None) is not None:
                    api.enable_custom_frame(self.hwnd)
                signature=(self.hwnd, self.widget.isWindow(), tuple(sorted((str(k),repr(v)) for k,v in self.settings.items())), T('base.panel'), T('base.white'), T('base.line'))
                if signature == self._last_signature:
                    wants_alpha = self.result.effective == 'transparent'
                    if not self.pixel_alpha or api is None or api.layered(self.hwnd) == wants_alpha:
                        return
                self._last_signature=signature
                self.result = self.apply_material(self.settings.get('windows_backdrop', 'auto'))
                self.widget.setProperty('nativeCaptionStatus', self.backend.caption(self.hwnd,
                    T('base.panel'), T('base.white'), T('base.line'), high_contrast=self.settings.get('high_contrast', False)))
            else:
                self.result = BackdropResult(self.settings.get('windows_backdrop', 'auto'), reason='not_native_windows')
            self.widget.setProperty('nativeBackdropActive', self.result.applied and self.prepared)
            self.widget.setProperty('nativeBackdropStatus', self.result.to_dict())
            self.widget.update()
            logging.getLogger(__name__).info('Backdrop: %s', self.result.to_dict())
        finally:
            self._applying = False

    def eventFilter(self, obj, event):
        if obj is self.widget:
            if event.type() in (QEvent.Type.Show, QEvent.Type.ParentChange, QEvent.Type.WinIdChange, QEvent.Type.WindowStateChange):
                self.prepare_surface()
                self.schedule()
            elif event.type() == QEvent.Type.Hide:self.timer.stop()
        return False

    def dispose(self):
        if self.closed:return
        self.closed = True
        try:self.timer.stop()
        except RuntimeError:pass
        if self.native and QApplication.instance():QApplication.instance().removeNativeEventFilter(self.filter)
        try:self.backend.clear(self.hwnd)
        except (OSError, AttributeError):pass
        try:self.widget.removeEventFilter(self);self.widget.setProperty('nativeBackdropActive', False)
        except RuntimeError:pass


def attach(widget, settings=None, *, pixel_alpha=False):
    controller = getattr(widget, '_native_backdrop', None)
    if controller is None:
        controller = NativeBackdrop(widget, settings, pixel_alpha=pixel_alpha); widget._native_backdrop = controller
        # Removal must happen before a parent is deleted; app retains filters.
        widget.destroyed.connect(lambda *_: controller.dispose())
    elif settings is not None:
        controller.configure(settings)
    return controller


def active(widget):
    return bool(widget and QWidget.window(widget).property('nativeBackdropActive'))


def tint_alpha(motion, material):
    tint = getattr(motion, 'window_tint', 76) / 100
    return round(255 * (tint if material == 'transparent' else tint * .42))


def paint_native_tint(painter, rect, alpha=36):
    """Clear old alpha every repaint; never fade text or accumulate opacity."""
    from PySide6.QtGui import QPainter, QLinearGradient
    painter.save();painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    painter.fillRect(rect,theme_rgba('base.bg', alpha))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    from PySide6.QtCore import QRectF
    r=QRectF(rect);g=QLinearGradient(r.topLeft(),r.bottomRight())
    g.setColorAt(0,theme_rgba('base.cyan', 12));g.setColorAt(1,theme_rgba('base.pink', 10));painter.fillRect(r,g)
    painter.restore()
