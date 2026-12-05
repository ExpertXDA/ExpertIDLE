"""Documented Windows 11 DWM backdrops and DPI diagnostics.

No injection, undocumented accent-policy APIs, desktop capture or registry writes.
The API is deliberately injectable so contract tests never masquerade as Windows
execution. HRESULT readback is not evidence of visual correctness or frame rate.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import ctypes as ct
import os
import sys
from typing import Any

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
BACKDROPS = {'off': 1, 'mica': 2, 'acrylic': 3}
MIN_BUILD = 22621

class Margins(ct.Structure):
    _fields_ = [(n, ct.c_int32) for n in ('left', 'right', 'top', 'bottom')]

class HighContrast(ct.Structure):
    _fields_ = [('size', ct.c_uint32), ('flags', ct.c_uint32), ('scheme', ct.c_void_p)]

@dataclass(frozen=True)
class Capabilities:
    windows: bool = False
    build: int = 0
    composition: bool = False
    transparency: bool = True
    high_contrast: bool = False
    remote: bool = False
    reason: str = ''

@dataclass(frozen=True)
class BackdropResult:
    requested: str
    effective: str = 'off'
    status: str = 'UNSUPPORTED'
    reason: str = ''
    hresult: int | None = None
    readback: int | None = None
    hwnd: int = 0
    native_visual_verified: bool = False

    @property
    def applied(self):
        return self.status == 'APPLIED' and self.effective != 'off'

    def to_dict(self):
        return asdict(self)


def choose_backdrop(requested: str, caps: Capabilities, *, glass=True, high_contrast=False):
    if requested not in ('auto', 'mica', 'acrylic', 'transparent', 'off'):
        requested = 'off'
    if requested == 'off' or not glass:
        return 'off', 'disabled_by_user'
    if high_contrast or caps.high_contrast:
        return 'off', 'high_contrast'
    if not caps.windows:
        return 'off', 'not_windows'
    if requested != 'transparent' and caps.build < MIN_BUILD:
        return 'off', 'requires_windows_11_22621'
    if not caps.composition:
        return 'off', 'composition_disabled'
    if not caps.transparency:
        return 'off', 'system_transparency_disabled'
    if caps.remote:
        return 'off', 'remote_session'
    return ('acrylic' if requested == 'auto' else requested), ''


class WinAPI:
    """Only instantiate on Windows. Fixed-width ABI, including on 64-bit Python."""
    def __init__(self):
        if os.name != 'nt':
            raise OSError('Windows APIs are unavailable')
        self.dwm = ct.WinDLL('dwmapi', use_last_error=True)
        self.user = ct.WinDLL('user32', use_last_error=True)
        self.dwm.DwmSetWindowAttribute.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_void_p, ct.c_uint32]
        self.dwm.DwmSetWindowAttribute.restype = ct.c_int32
        self.dwm.DwmGetWindowAttribute.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_void_p, ct.c_uint32]
        self.dwm.DwmGetWindowAttribute.restype = ct.c_int32
        self.dwm.DwmExtendFrameIntoClientArea.argtypes = [ct.c_void_p, ct.POINTER(Margins)]
        self.dwm.DwmExtendFrameIntoClientArea.restype = ct.c_int32
        self.dwm.DwmIsCompositionEnabled.argtypes = [ct.POINTER(ct.c_int32)]
        self.dwm.DwmIsCompositionEnabled.restype = ct.c_int32
        self.user.IsWindow.argtypes = [ct.c_void_p]; self.user.IsWindow.restype = ct.c_int32
        self.user.SetWindowPos.argtypes = [ct.c_void_p,ct.c_void_p,ct.c_int32,ct.c_int32,
                                          ct.c_int32,ct.c_int32,ct.c_uint32]
        self.user.SetWindowPos.restype = ct.c_int32
        self.user.GetWindowThreadProcessId.argtypes = [ct.c_void_p, ct.POINTER(ct.c_uint32)]
        self.user.GetWindowThreadProcessId.restype = ct.c_uint32
        from ctypes.wintypes import POINT
        self.user.ScreenToClient.argtypes = [ct.c_void_p, ct.POINTER(POINT)]
        self.user.ScreenToClient.restype = ct.c_int32
        self.user.GetCursorPos.argtypes = [ct.POINTER(POINT)]
        self.user.GetCursorPos.restype = ct.c_int32
        self.user.GetWindowLongPtrW.argtypes = [ct.c_void_p, ct.c_int32]
        self.user.GetWindowLongPtrW.restype = ct.c_ssize_t
        self.user.SetWindowLongPtrW.argtypes = [ct.c_void_p, ct.c_int32, ct.c_ssize_t]
        self.user.SetWindowLongPtrW.restype = ct.c_ssize_t
        self.user.IsZoomed.argtypes = [ct.c_void_p]; self.user.IsZoomed.restype = ct.c_int32
        self.user.MonitorFromWindow.argtypes = [ct.c_void_p, ct.c_uint32]
        self.user.MonitorFromWindow.restype = ct.c_void_p
        self.user.GetMonitorInfoW.argtypes = [ct.c_void_p, ct.c_void_p]
        self.user.GetMonitorInfoW.restype = ct.c_int32
        self.user.SendMessageW.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_size_t, ct.c_ssize_t]
        self.user.SendMessageW.restype = ct.c_ssize_t
        self.user.SetCapture.argtypes = [ct.c_void_p]; self.user.SetCapture.restype = ct.c_void_p
        self.user.ReleaseCapture.argtypes = []; self.user.ReleaseCapture.restype = ct.c_int32
        self.user.SystemParametersInfoW.argtypes = [ct.c_uint32, ct.c_uint32, ct.c_void_p, ct.c_uint32]
        self.user.SystemParametersInfoW.restype = ct.c_int32
        self.user.GetSystemMetrics.argtypes = [ct.c_int32]; self.user.GetSystemMetrics.restype = ct.c_int32
        self.user.GetDpiForWindow.argtypes = [ct.c_void_p]; self.user.GetDpiForWindow.restype = ct.c_uint32
        self.user.GetWindowDpiAwarenessContext.argtypes = [ct.c_void_p]
        self.user.GetWindowDpiAwarenessContext.restype = ct.c_void_p
        self.user.AreDpiAwarenessContextsEqual.argtypes = [ct.c_void_p, ct.c_void_p]
        self.user.AreDpiAwarenessContextsEqual.restype = ct.c_int32

    def capabilities(self):
        composition = ct.c_int32()
        hr = self.dwm.DwmIsCompositionEnabled(ct.byref(composition))
        contrast = HighContrast(ct.sizeof(HighContrast), 0, None)
        hc_ok = self.user.SystemParametersInfoW(0x0042, ct.sizeof(contrast), ct.byref(contrast), 0)
        transparency = True
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                transparency = bool(winreg.QueryValueEx(key, 'EnableTransparency')[0])
        except OSError:
            pass
        return Capabilities(True, sys.getwindowsversion().build, hr >= 0 and bool(composition.value),
                            transparency, bool(contrast.flags & 1) if hc_ok else True,
                            bool(self.user.GetSystemMetrics(0x1000)), '' if hc_ok else 'contrast_query_failed')

    def valid(self, hwnd):
        if not self.user.IsWindow(hwnd):return False
        pid=ct.c_uint32();self.user.GetWindowThreadProcessId(hwnd,ct.byref(pid))
        return pid.value==os.getpid()
    def place_behind(self,hwnd,front):
        flags=0x0001|0x0002|0x0010|0x0200  # keep geometry, activation and owner z-order
        return bool(self.user.SetWindowPos(hwnd,front,0,0,0,0,flags))

    def enable_custom_frame(self, hwnd):
        # Caption, thick frame, system menu and both caption commands are
        # required by the system move/resize loop and Snap.
        frame_styles = 0x00CF0000
        style = self.user.GetWindowLongPtrW(hwnd, -16)
        updated = (style & ~0x80000000) | frame_styles  # Replace WS_POPUP.
        if style != updated:
            self.user.SetWindowLongPtrW(hwnd, -16, updated)
            self.user.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0037)

    def fit_maximized_client(self, hwnd, rect_address):
        if not self.user.IsZoomed(hwnd):
            return
        from ctypes.wintypes import RECT

        class MonitorInfo(ct.Structure):
            _fields_ = [('size', ct.c_uint32), ('bounds', RECT),
                        ('work', RECT), ('flags', ct.c_uint32)]

        info = MonitorInfo(ct.sizeof(MonitorInfo))
        monitor = self.user.MonitorFromWindow(hwnd, 2)
        if self.user.GetMonitorInfoW(monitor, ct.byref(info)):
            rect = RECT.from_address(rect_address)
            rect.left = max(rect.left, info.work.left)
            rect.top = max(rect.top, info.work.top)
            rect.right = min(rect.right, info.work.right)
            rect.bottom = min(rect.bottom, info.work.bottom)

    def toggle_maximized(self, hwnd):
        # Use the same restore placement as the system's Snap and drag loop.
        command = 0xF120 if self.user.IsZoomed(hwnd) else 0xF030
        self.user.SendMessageW(hwnd, 0x0112, command, 0)

    def layered(self, hwnd):
        return bool(self.user.GetWindowLongPtrW(hwnd, -20) & 0x00080000)
    def set_layered(self, hwnd, enabled):
        flags = self.user.GetWindowLongPtrW(hwnd, -20)
        updated = flags | 0x00080000 if enabled else flags & ~0x00080000
        if flags != updated:
            self.user.SetWindowLongPtrW(hwnd, -20, updated)
        return self.layered(hwnd) == enabled
    def client_point(self, hwnd, x, y):
        from ctypes.wintypes import POINT
        point = POINT(x, y)
        if self.user.ScreenToClient(hwnd, ct.byref(point)):
            return point.x, point.y
        return None
    def cursor_in_client(self, hwnd):
        from ctypes.wintypes import POINT
        point = POINT()
        if self.user.GetCursorPos(ct.byref(point)) and self.user.ScreenToClient(hwnd, ct.byref(point)):
            return point.x, point.y
        return None

    def set(self, hwnd, attr, value):
        value = ct.c_int32(value)
        return int(self.dwm.DwmSetWindowAttribute(hwnd, attr, ct.byref(value), ct.sizeof(value)))
    def get(self, hwnd, attr):
        value = ct.c_int32()
        hr = self.dwm.DwmGetWindowAttribute(hwnd, attr, ct.byref(value), ct.sizeof(value))
        return int(hr), value.value
    def extend(self, hwnd, enable):
        value = Margins(*([-1] * 4 if enable else [0] * 4))
        return int(self.dwm.DwmExtendFrameIntoClientArea(hwnd, ct.byref(value)))
    def dpi(self, hwnd):
        context = self.user.GetWindowDpiAwarenessContext(hwnd)
        return {'dpi': int(self.user.GetDpiForWindow(hwnd)),
                'per_monitor_v2': bool(self.user.AreDpiAwarenessContextsEqual(context, ct.c_void_p(-4))),
                'layered': self.layered(hwnd),
                'native_frame': bool(self.user.GetWindowLongPtrW(hwnd, -16) & 0x00C00000)}


class BackdropBackend:
    def __init__(self, api=None):
        self.api = api
        self.error = ''
        if self.api is None and os.name == 'nt':
            try:
                self.api = WinAPI()
            except (OSError, AttributeError) as exc:
                self.error = str(exc)

    def capabilities(self):
        if self.api is None:
            return Capabilities(reason=self.error or 'not_windows')
        try:
            return self.api.capabilities()
        except (OSError, AttributeError) as exc:
            return Capabilities(windows=True, reason=str(exc))

    def clear(self, hwnd):
        if self.api is not None and hwnd and self.api.valid(hwnd):
            self.api.set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, BACKDROPS['off'])
            self.api.extend(hwnd, False)

    def caption(self, hwnd, background, foreground, border, *, high_contrast=False):
        """Documented Windows 11 caption colors, independent of glass support.

        COLORREF is BGR in the low 24 bits. Readback is an API contract result,
        not proof of displayed pixels on the user's monitor.
        """
        caps = self.capabilities()
        if self.api is None or not caps.windows or caps.build < 22000:
            return {'status': 'NOT_RUN', 'reason': 'unsupported_platform'}
        if not hwnd or not self.api.valid(hwnd):
            return {'status': 'FAILED', 'reason': 'invalid_hwnd'}
        def colorref(value):
            if not isinstance(value, str) or len(value) != 7 or value[0] != '#':
                raise ValueError('caption color must be #RRGGBB')
            rgb = int(value[1:], 16)
            return ((rgb & 255) << 16) | (rgb & 65280) | ((rgb >> 16) & 255)
        try:
            defaults = high_contrast or caps.high_contrast
            values = {34: 0xffffffff if defaults else colorref(border),
                      35: 0xffffffff if defaults else colorref(background),
                      36: 0xffffffff if defaults else colorref(foreground)}
            # Determine native caption-button style from the actual theme.
            rgb = int(background[1:], 16)
            dark = .2126 * ((rgb >> 16) & 255) + .7152 * ((rgb >> 8) & 255) + .0722 * (rgb & 255) < 128
            if not defaults:self.api.set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark))
            checked = {}
            for attr, value in values.items():
                hr = self.api.set(hwnd, attr, value); read_hr, raw = self.api.get(hwnd, attr)
                checked[str(attr)] = hr >= 0 and read_hr >= 0 and (raw & 0xffffffff) == value
            return {'status': 'APPLIED' if all(checked.values()) else 'FAILED',
                    'readback': checked, 'native_visual_verified': False}
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            return {'status': 'FAILED', 'reason': str(exc)}

    def apply(self, hwnd, requested='auto', *, glass=True, high_contrast=False):
        if requested == 'transparent':
            return BackdropResult(requested, reason='requires_alpha_surface', hwnd=hwnd)
        caps = self.capabilities()
        effective, reason = choose_backdrop(requested, caps, glass=glass, high_contrast=high_contrast)
        if os.environ.get('EXPERTIDLE_NO_SYSTEM_GLASS') == '1':
            effective, reason = 'off', 'disabled_by_environment'
        if self.api is None:
            return BackdropResult(requested, reason=reason or self.error)
        if not hwnd or not self.api.valid(hwnd):
            return BackdropResult(requested, status='FAILED', reason='invalid_hwnd', hwnd=hwnd)
        try:
            # A dark native caption is independent of transparent materials.
            self.api.set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
            self.api.set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, 2)
            if effective == 'off':
                self.clear(hwnd)
                return BackdropResult(requested, status='DISABLED', reason=reason, hwnd=hwnd)
            # Layered opacity is deliberately not used: it fades text and cannot
            # be treated as DWM material support. Retain the native window frame.
            if self.api.layered(hwnd):
                self.clear(hwnd)
                return BackdropResult(requested, status='FAILED', reason='layered_window', hwnd=hwnd)
            hr = self.api.extend(hwnd, True)
            if hr < 0:
                self.clear(hwnd)
                return BackdropResult(requested, status='FAILED', reason='frame_extension_failed', hresult=hr, hwnd=hwnd)
            hr = self.api.set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, BACKDROPS[effective])
            read_hr, readback = self.api.get(hwnd, DWMWA_SYSTEMBACKDROP_TYPE)
            if hr < 0 or read_hr < 0 or readback != BACKDROPS[effective]:
                self.clear(hwnd)
                return BackdropResult(requested, status='FAILED', reason='backdrop_rejected',
                                      hresult=hr if hr < 0 else read_hr, readback=readback, hwnd=hwnd)
            return BackdropResult(requested, effective, 'APPLIED', hresult=hr, readback=readback, hwnd=hwnd)
        except (OSError, AttributeError, ValueError) as exc:
            try:
                self.clear(hwnd)
            except (OSError, AttributeError):
                pass
            return BackdropResult(requested, status='FAILED', reason=str(exc), hwnd=hwnd)


def enable_dpi_awareness():
    """Call before any Qt HWND. Access-denied may mean a manifest already set it."""
    if os.name != 'nt':
        return {'status': 'NOT_RUN', 'reason': 'not_windows'}
    try:
        api = ct.WinDLL('user32', use_last_error=True)
        api.SetProcessDpiAwarenessContext.argtypes = [ct.c_void_p]
        api.SetProcessDpiAwarenessContext.restype = ct.c_int32
        ok = bool(api.SetProcessDpiAwarenessContext(ct.c_void_p(-4)))
        error = ct.get_last_error() if not ok else 0
        # A host may already have a System-DPI process manifest. Window creation
        # uses the UI thread context; do not treat access-denied as PMv2 proof.
        api.SetThreadDpiAwarenessContext.argtypes = [ct.c_void_p]
        api.SetThreadDpiAwarenessContext.restype = ct.c_void_p
        previous = api.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        return {'status': 'REQUESTED' if ok else 'ALREADY_SET_OR_DENIED',
                'error': error, 'thread_request_succeeded': bool(previous)}
    except (OSError, AttributeError) as exc:
        return {'status': 'UNSUPPORTED', 'reason': str(exc)}
