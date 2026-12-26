"""System tray icon. Red while someone is connected."""

import pystray
from PIL import Image, ImageDraw


def _image(active: bool) -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color = (198, 40, 40) if active else (0, 58, 153)
    draw.rounded_rectangle((4, 10, 60, 46), radius=6, fill=color)
    draw.rectangle((26, 46, 38, 54), fill=color)
    draw.rectangle((18, 54, 46, 58), fill=color)
    if active:
        draw.ellipse((22, 18, 42, 38), fill=(255, 255, 255))
    return image


class Tray:
    def __init__(self, on_open, on_stop, on_quit):
        self._active = False
        menu = pystray.Menu(
            pystray.MenuItem("Open", lambda: on_open(), default=True),
            pystray.MenuItem("Stop sharing now", lambda: on_stop(), enabled=lambda _: self._active),
            pystray.MenuItem("Quit", lambda: on_quit()),
        )
        self.icon = pystray.Icon("remote-desktop", _image(False), "Remote Desktop: not sharing", menu)

    def start(self) -> None:
        self.icon.run_detached()

    def set_active(self, active: bool, text: str) -> None:
        if active != self._active:
            self._active = active
            self.icon.icon = _image(active)
            self.icon.update_menu()
        self.icon.title = f"Remote Desktop: {text}"[:127]

    def stop(self) -> None:
        self.icon.stop()
