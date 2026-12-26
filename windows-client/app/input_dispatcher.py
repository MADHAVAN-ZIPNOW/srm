"""Turns messages from the viewer's data channel into input, after checking each one."""

import json
import math
import time
from collections import deque

from app.consent_manager import SessionGate
from app.remote_keyboard import Keyboard
from app.remote_mouse import BUTTONS, Mouse

EVENTS_PER_SECOND = 500


def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("not a number")
    return float(value)


class InputDispatcher:
    def __init__(self, gate: SessionGate, mouse: Mouse, keyboard: Keyboard):
        self.gate = gate
        self.mouse = mouse
        self.keyboard = keyboard
        self._recent: deque[float] = deque(maxlen=EVENTS_PER_SECOND)

    def handle(self, raw: str) -> bool:
        """True if something was injected."""
        if not self.gate.may_inject():
            self.release_all()
            return False
        try:
            if len(raw) > 500:
                return False
            event = json.loads(raw)
            kind = event["t"]
            if kind == "release":
                self.release_all()
                return True
            now = time.monotonic()
            release = kind == "up" or (kind == "key" and event.get("a") == "up")
            # Releases are never dropped, so nothing can stay stuck down.
            if not release and len(self._recent) == EVENTS_PER_SECOND and now - self._recent[0] < 1:
                return False
            self._recent.append(now)

            if kind == "key":
                if event["a"] not in ("down", "up"):
                    return False
                self.keyboard.key(str(event["code"])[:32], str(event["key"])[:32], event["a"] == "down")
            elif kind in ("move", "down", "up", "wheel"):
                x, y = _number(event["x"]), _number(event["y"])
                if kind in ("down", "up") and event["b"] not in BUTTONS:
                    return False
                self.mouse.move(x, y)
                if kind in ("down", "up"):
                    self.mouse.button(event["b"], kind == "down")
                elif kind == "wheel":
                    self.mouse.wheel(_number(event["dx"]), _number(event["dy"]))
            else:
                return False
        except (ValueError, KeyError, TypeError):
            return False
        self.gate.note_input()
        return True

    def release_all(self) -> None:
        # A release can complete a click on our own window, so it counts as remote input.
        if self.mouse.pressed or self.keyboard.pressed:
            self.gate.note_input()
        self.mouse.release_all()
        self.keyboard.release_all()
