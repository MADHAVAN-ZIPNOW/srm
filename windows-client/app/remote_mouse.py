"""Mouse control. Positions arrive as fractions (0..1) of the captured monitor, so the
viewer's window size, zoom and display scaling do not matter."""

from app.windows_api import Rect

MOVE, ABSOLUTE, VIRTUALDESK, WHEEL, HWHEEL = 0x0001, 0x8000, 0x4000, 0x0800, 0x1000
BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
WHEEL_LIMIT = 1200


def to_absolute(x: float, y: float, monitor: Rect, desktop: Rect) -> tuple[int, int]:
    """Fraction of one monitor -> SendInput's 0..65535 across the whole virtual desktop."""
    x = min(max(x, 0.0), 1.0)
    y = min(max(y, 0.0), 1.0)
    pixel_x = monitor.left + round(x * (monitor.width - 1))
    pixel_y = monitor.top + round(y * (monitor.height - 1))
    return (
        round((pixel_x - desktop.left) * 65535 / max(desktop.width - 1, 1)),
        round((pixel_y - desktop.top) * 65535 / max(desktop.height - 1, 1)),
    )


class Mouse:
    def __init__(self, injector, monitor: Rect, desktop: Rect):
        self.injector = injector
        self.monitor = monitor
        self.desktop = desktop
        self.pressed: set[str] = set()

    def move(self, x: float, y: float) -> None:
        dx, dy = to_absolute(x, y, self.monitor, self.desktop)
        self.injector.mouse(MOVE | ABSOLUTE | VIRTUALDESK, dx, dy)

    def button(self, name: str, down: bool) -> None:
        if down:
            self.pressed.add(name)
        elif name in self.pressed:
            self.pressed.discard(name)
        else:
            return
        self.injector.mouse(BUTTONS[name][0 if down else 1])

    def wheel(self, dx: float, dy: float) -> None:
        """Browser deltas: positive means down/right. Windows: positive wheel means up."""
        clamp = lambda v: int(max(-WHEEL_LIMIT, min(WHEEL_LIMIT, v)))
        if clamp(dy):
            self.injector.mouse(WHEEL, data=-clamp(dy))
        if clamp(dx):
            self.injector.mouse(HWHEEL, data=clamp(dx))

    def release_all(self) -> None:
        for name in list(self.pressed):
            self.button(name, False)
