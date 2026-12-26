"""Captures one whole monitor with Windows Graphics Capture."""

import threading

import numpy as np
from windows_capture import WindowsCapture


class ScreenCapture:
    def __init__(self, monitor_index: int, frames_per_second: int = 20):
        self.monitor_index = monitor_index
        self._interval_ms = max(1000 // frames_per_second, 15)
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._sequence = 0
        self._control = None
        self.closed = False

    def start(self) -> None:
        # draw_border is left at the default, so Windows shows its yellow capture border.
        capture = WindowsCapture(
            cursor_capture=True,
            monitor_index=self.monitor_index,
            minimum_update_interval=self._interval_ms,
        )

        @capture.event
        def on_frame_arrived(frame, control):
            image = frame.frame_buffer.copy()  # the buffer is only valid during this call
            with self._lock:
                self._frame = image
                self._sequence += 1

        @capture.event
        def on_closed():
            self.closed = True

        self._control = capture.start_free_threaded()

    def latest(self) -> tuple[np.ndarray | None, int]:
        """The newest BGRA frame and its number. Windows sends frames only on change."""
        with self._lock:
            return self._frame, self._sequence

    def stop(self) -> None:
        control, self._control = self._control, None
        if control:
            control.stop()
        with self._lock:
            self._frame = None
