"""Entry point: `python -m app.main` (or the built .exe)."""

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler

from app.config import APP_NAME, data_dir
from app.windows_api import enable_dpi_awareness


def self_test() -> int:
    """Checks that capture and video encoding work on this laptop. Saves and sends nothing."""
    import asyncio
    import time

    from app.screen_capture import ScreenCapture
    from app.webrtc_client import PeerSession, ScreenTrack, new_event_loop
    from app.windows_api import list_monitors

    monitor = list_monitors()[0]
    capture = ScreenCapture(monitor.index)
    capture.start()
    deadline = time.monotonic() + 10
    while capture.latest()[0] is None and time.monotonic() < deadline:
        time.sleep(0.05)
    image = capture.latest()[0]

    async def encode() -> bool:
        track = ScreenTrack(capture, 20, (monitor.rect.width, monitor.rect.height))
        peer = PeerSession(track, [], lambda _: None)
        offer = await peer.create_offer()
        frame = await track.recv()
        await peer.close()
        return "H264" in offer and frame.width > 2

    ok = image is not None and asyncio.run(encode(), loop_factory=new_event_loop)
    capture.stop()
    size = "none" if image is None else f"{image.shape[1]}x{image.shape[0]}"
    (data_dir() / "self-test.txt").write_text(f"{'PASS' if ok else 'FAIL'} captured={size}\n", encoding="utf-8")
    return 0 if ok else 1


def main() -> None:
    enable_dpi_awareness()
    handlers: list[logging.Handler] = [
        RotatingFileHandler(data_dir() / "client.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    ]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)

    if "--self-test" in sys.argv:
        sys.exit(self_test())

    ctypes.windll.kernel32.CreateMutexW(None, False, f"Local\\{APP_NAME}")
    if ctypes.windll.kernel32.GetLastError() == 183:  # already running
        ctypes.windll.user32.MessageBoxW(None, "Remote Desktop is already running (see the tray).", APP_NAME, 0x40)
        return

    from app.ui import App

    App(minimized="--minimized" in sys.argv).run()


if __name__ == "__main__":
    main()
