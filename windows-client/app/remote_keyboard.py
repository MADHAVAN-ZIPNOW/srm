"""Keyboard control. Plain typing is sent as characters (so keyboard layouts do not matter);
shortcuts and special keys are sent as Windows virtual key codes."""

KEYUP, EXTENDED, UNICODE = 0x0002, 0x0001, 0x0004

# Browser KeyboardEvent.code -> Windows virtual key
VK: dict[str, int] = {
    **{f"Key{chr(c)}": c for c in range(ord("A"), ord("Z") + 1)},
    **{f"Digit{d}": 0x30 + d for d in range(10)},
    **{f"Numpad{d}": 0x60 + d for d in range(10)},
    **{f"F{n}": 0x6F + n for n in range(1, 25)},
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "NumpadEnter": 0x0D, "Pause": 0x13,
    "CapsLock": 0x14, "Escape": 0x1B, "Space": 0x20, "PageUp": 0x21, "PageDown": 0x22,
    "End": 0x23, "Home": 0x24, "ArrowLeft": 0x25, "ArrowUp": 0x26, "ArrowRight": 0x27,
    "ArrowDown": 0x28, "PrintScreen": 0x2C, "Insert": 0x2D, "Delete": 0x2E,
    "MetaLeft": 0x5B, "MetaRight": 0x5C, "ContextMenu": 0x5D,
    "NumpadMultiply": 0x6A, "NumpadAdd": 0x6B, "NumpadSubtract": 0x6D, "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F, "NumLock": 0x90, "ScrollLock": 0x91,
    "ShiftLeft": 0xA0, "ShiftRight": 0xA1, "ControlLeft": 0xA2, "ControlRight": 0xA3,
    "AltLeft": 0xA4, "AltRight": 0xA5,
    "Semicolon": 0xBA, "Equal": 0xBB, "Comma": 0xBC, "Minus": 0xBD, "Period": 0xBE, "Slash": 0xBF,
    "Backquote": 0xC0, "BracketLeft": 0xDB, "Backslash": 0xDC, "BracketRight": 0xDD,
    "Quote": 0xDE, "IntlBackslash": 0xE2,
}  # fmt: skip

EXTENDED_CODES = {
    "NumpadEnter", "NumpadDivide", "PageUp", "PageDown", "End", "Home", "ArrowLeft", "ArrowUp",
    "ArrowRight", "ArrowDown", "Insert", "Delete", "PrintScreen", "MetaLeft", "MetaRight",
    "ContextMenu", "ControlRight", "AltRight", "NumLock",
}  # fmt: skip

SHORTCUT_MODIFIERS = {"ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft", "MetaRight"}


class Keyboard:
    def __init__(self, injector):
        self.injector = injector
        self.pressed: set[str] = set()

    def key(self, code: str, key: str, down: bool) -> None:
        printable = len(key) == 1 and key.isprintable()
        alt_gr = {"ControlLeft", "AltRight"} <= self.pressed
        if printable and (alt_gr or not self.pressed & SHORTCUT_MODIFIERS):
            if down:
                if alt_gr:  # the character is already composed; lift AltGr around it
                    self._vk("ControlLeft", False)
                    self._vk("AltRight", False)
                self._text(key)
            return
        if code not in VK:
            return
        if down:
            self.pressed.add(code)
        elif code in self.pressed:
            self.pressed.discard(code)
        else:
            return
        self._vk(code, down)

    def _vk(self, code: str, down: bool) -> None:
        flags = (0 if down else KEYUP) | (EXTENDED if code in EXTENDED_CODES else 0)
        self.injector.key(VK[code], 0, flags)

    def _text(self, text: str) -> None:
        data = text.encode("utf-16-le")
        units = [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]
        for unit in units:
            self.injector.key(0, unit, UNICODE)
        for unit in units:
            self.injector.key(0, unit, UNICODE | KEYUP)

    def release_all(self) -> None:
        for code in list(self.pressed):
            self.pressed.discard(code)
            self._vk(code, False)
