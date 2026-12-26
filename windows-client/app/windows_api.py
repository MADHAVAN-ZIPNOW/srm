"""Thin ctypes wrappers: monitors and SendInput. No third-party input library."""

import ctypes
import threading
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class Monitor:
    index: int  # 1-based, the numbering windows-capture uses
    rect: Rect
    primary: bool

    @property
    def name(self) -> str:
        star = " (main)" if self.primary else ""
        return f"Monitor {self.index}: {self.rect.width}x{self.rect.height}{star}"


def enable_dpi_awareness() -> None:
    """Without this Windows reports scaled sizes and clicks land in the wrong place."""
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor, version 2


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def list_monitors() -> list[Monitor]:
    found: list[Monitor] = []
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def callback(handle, _dc, _rect, _data):
        info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        if user32.GetMonitorInfoW(wintypes.HMONITOR(handle), ctypes.byref(info)):
            r = info.rcMonitor
            rect = Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
            found.append(Monitor(len(found) + 1, rect, bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, callback_type(callback), 0)
    return found


def virtual_desktop() -> Rect:
    return Rect(*(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79)))


_ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


def watch_physical_mouse(callback) -> None:
    """Calls `callback` when the real mouse moves or clicks (not input we injected).
    Nothing about the event is kept. The keyboard is not watched at all."""
    hook_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_type, ctypes.c_void_p, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p

    def hook(code, wparam, lparam):
        if code == 0 and not ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents.flags & 0x1:
            callback()
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def loop():
        procedure = hook_type(hook)  # must stay referenced while the hook lives
        if not user32.SetWindowsHookExW(14, procedure, None, 0):  # WH_MOUSE_LL
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            pass

    threading.Thread(target=loop, daemon=True).start()


class SendInput:
    """The real injector. Windows itself blocks it on the lock screen, UAC and elevated apps."""

    def mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        event = _INPUT(type=0)
        event.u.mi = _MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        self._send(event)

    def key(self, vk: int, scan: int, flags: int) -> None:
        if vk and not scan:
            scan = user32.MapVirtualKeyW(vk, 0)
        event = _INPUT(type=1)
        event.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        self._send(event)

    def _send(self, event: _INPUT) -> None:
        user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT))
