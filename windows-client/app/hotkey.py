"""Emergency stop from anywhere: Ctrl+Alt+Shift+Q."""

import ctypes
import logging
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
TEXT = "Ctrl+Alt+Shift+Q"


def listen(callback) -> None:
    def loop():
        # MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT. The second one (with MOD_WIN)
        # keeps the hotkey working even if something is holding the Windows key down.
        base = 0x1 | 0x2 | 0x4 | 0x4000
        user32.RegisterHotKey(None, 2, base | 0x8, ord("Q"))
        if not user32.RegisterHotKey(None, 1, base, ord("Q")):
            logging.getLogger(__name__).warning("%s is already used by another program", TEXT)
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:  # WM_HOTKEY
                callback()

    threading.Thread(target=loop, daemon=True).start()
