"""The real tkinter window, driven by code. Windows appear briefly while this runs."""

import asyncio
import time
import tkinter as tk

import pytest

from app import device_manager, hotkey, ui
from app.config import Settings
from app.consent_manager import LocalGrants, SessionGate


class NoTray:
    def __init__(self, *_):
        self.active = False

    def start(self):
        pass

    def set_active(self, active, text):
        self.active = active

    def stop(self):
        pass


class FakeApi:
    def __init__(self):
        self.calls = []

    async def viewers(self):
        return [
            {
                "id": "v1",
                "username": "sam",
                "email": "sam@example.com",
                "approval_status": "pending",
                "viewing_permission": False,
                "recording_permission": False,
                "remote_control_permission": False,
            }
        ]

    async def set_permission(self, *args):
        self.calls.append(args)


class FakeAgent:
    status = "Connected. Waiting."

    def __init__(self, folder):
        self.gate = SessionGate(server_connected=True)
        self.api = FakeApi()
        self.grants = LocalGrants(folder / "grants.json")

    def halt(self):
        pass

    def refresh_ceiling(self):
        pass


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def find(root, text, button=False):
    for widget in walk(root):
        if button and not hasattr(widget, "invoke"):
            continue
        if "text" in widget.keys() and str(widget.cget("text")).startswith(text):
            return widget
    raise AssertionError(f"No widget starting with {text!r}")


def pump(app, seconds=0.6):
    end = app._loop.time() + seconds
    while app._loop.time() < end:
        app.root.update()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(ui, "Tray", NoTray)
    monkeypatch.setattr(hotkey, "listen", lambda callback: None)
    monkeypatch.setattr(ui, "watch_physical_mouse", lambda callback: None)
    monkeypatch.setattr(ui.Settings, "load", classmethod(lambda cls: Settings()))
    monkeypatch.setattr(ui.Settings, "save", lambda self: None)
    monkeypatch.setattr(device_manager, "starts_with_windows", lambda: False)
    warnings = []
    monkeypatch.setattr(ui.messagebox, "showwarning", lambda *a, **k: warnings.append(a))
    for attempt in range(5):
        try:
            instance = ui.App()
            break
        except tk.TclError:  # Tcl sometimes fails to read its own files when reopened quickly
            if attempt == 4:
                raise
            time.sleep(0.5)
    instance.warnings = warnings
    yield instance
    instance.root.destroy()
    instance._loop.call_soon_threadsafe(instance._loop.stop)


def test_first_run_asks_to_register(app):
    find(app.root, "Register this laptop")
    find(app.root, "Server address")


def test_main_window_indicator_and_self_grant_protection(app, tmp_path):
    app.agent = FakeAgent(tmp_path)
    app._main_screen()
    app.refresh_viewers()
    pump(app)
    find(app.root, "sam (sam@example.com)  - asking for access")
    record = find(app.root, "Record it")
    assert record.instate(["disabled"])  # viewing must be granted first
    assert app.indicator is None and not app.tray.active

    gate = app.agent.gate
    gate.allow("s", "sam", "sam@example.com", {"viewing", "remote_control"})
    gate.start("s", {"viewing": True, "remote_control": True})
    gate.set_control(True)
    gate.recording = True
    app.changed_now()
    text = app.indicator.label.cget("text")
    assert "sam can see your screen" in text and "CONTROLLING" in text and "RECORDING" in text
    assert app.tray.active

    # While someone controls the laptop, nothing can be granted from this window.
    find(app.root, "See my screen").invoke()
    pump(app)
    assert app.agent.api.calls == [] and app.warnings

    gate.end()
    app.changed_now()
    assert app.indicator is None and not app.tray.active
    gate.last_input_at = float("-inf")
    find(app.root, "See my screen").invoke()
    pump(app)
    assert app.agent.api.calls == [("v1", "viewing", True)]


@pytest.mark.parametrize(("button", "expected"), [("Allow", True), ("Reject", False), (None, False)])
def test_consent_prompt(app, button, expected):
    future = asyncio.run_coroutine_threadsafe(app.ask_consent({"username": "sam"}, 2), app._loop)
    pump(app)
    window = next(w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel))
    assert window.title() == "Allow remote access?"
    if button:
        find(window, button, button=True).invoke()
    pump(app, 2.5 if button is None else 0.6)  # no answer means no
    assert future.result(timeout=1) is expected
    assert not window.winfo_exists()
