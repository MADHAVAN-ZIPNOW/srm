import json
import time

import pytest

from app.config import normalize_server_url
from app.consent_manager import LocalGrants, SessionGate
from app.input_dispatcher import InputDispatcher
from app.remote_keyboard import EXTENDED, KEYUP, UNICODE, Keyboard
from app.remote_mouse import WHEEL, Mouse, to_absolute
from app.webrtc_client import height_for_bitrate, scaled_size
from app.windows_api import Rect

ALL = {"viewing": True, "recording": True, "remote_control": True}
SCREEN = Rect(0, 0, 1920, 1080)


class FakeInjector:
    def __init__(self):
        self.events = []

    def mouse(self, flags, dx=0, dy=0, data=0):
        self.events.append(("mouse", flags, dx, dy, data))

    def key(self, vk, scan, flags):
        self.events.append(("key", vk, scan, flags))


def controlling_gate():
    gate = SessionGate(server_connected=True)
    gate.allow("s1", "sam", "sam@example.com", set(ALL))
    assert gate.start("s1", ALL)
    gate.set_control(True)
    return gate


def dispatcher(gate):
    injector = FakeInjector()
    return InputDispatcher(gate, Mouse(injector, SCREEN, SCREEN), Keyboard(injector)), injector


def send(target, **event):
    return target.handle(json.dumps(event))


def test_a_session_nobody_allowed_never_starts():
    gate = SessionGate(server_connected=True)
    assert not gate.start("unknown", ALL)
    assert gate.session_id is None


@pytest.mark.parametrize(
    "take_away",
    [
        lambda g: g.set_control(False),
        lambda g: g.set_permissions({"viewing": True}),
        lambda g: g.lost_server(),
        lambda g: g.end(),
        lambda g: g.local_activity(),
    ],
)
def test_input_is_ignored_and_held_keys_released(take_away):
    gate = controlling_gate()
    target, injector = dispatcher(gate)
    assert send(target, t="key", a="down", code="ShiftLeft", key="Shift")
    assert send(target, t="down", b="left", x=0.5, y=0.5)
    take_away(gate)
    injector.events.clear()
    assert not send(target, t="move", x=0.1, y=0.1)
    kinds = [e[0] for e in injector.events]
    assert sorted(kinds) == ["key", "mouse"]  # just the two releases
    assert not target.keyboard.pressed and not target.mouse.pressed


def test_control_needs_the_permission():
    gate = SessionGate(server_connected=True)
    gate.allow("s1", "sam", "sam@example.com", set(ALL))
    gate.start("s1", {"viewing": True})
    gate.set_control(True)
    assert not gate.may_inject()


def test_ended_sessions_need_a_new_allow():
    gate = controlling_gate()
    gate.end()
    assert not gate.start("s1", ALL)


def test_the_server_cannot_grant_more_than_was_ticked_here():
    gate = SessionGate(server_connected=True)
    gate.allow("s1", "sam", "sam@example.com", {"viewing"})
    assert gate.start("s1", ALL)
    gate.set_permissions(ALL)
    gate.set_control(True)
    assert gate.permissions == {"viewing": True, "recording": False, "remote_control": False}
    assert not gate.may_inject()


def test_an_allow_cannot_be_saved_for_later():
    gate = SessionGate(server_connected=True)
    gate.allow("s1", "sam", "sam@example.com", set(ALL))
    gate.consented["s1"] = time.monotonic() - 61
    assert not gate.start("s1", ALL)
    gate.allow("s2", "sam", "sam@example.com", set(ALL))
    gate.end()  # Stop also withdraws an Allow not yet used
    assert not gate.start("s2", ALL)


def test_letting_go_of_a_remote_click_counts_as_remote_input():
    gate = controlling_gate()
    target, _ = dispatcher(gate)
    send(target, t="down", b="left", x=0.5, y=0.5)
    gate.last_input_at = float("-inf")  # held for a long time
    gate.set_control(False)
    target.release_all()
    assert gate.remote_input_recently()


def test_local_grants_are_remembered(tmp_path):
    grants = LocalGrants(tmp_path / "grants.json")
    grants.set("Sam@Example.com", "viewing", True)
    grants.set("sam@example.com", "remote_control", True)
    assert LocalGrants(grants.path).get("sam@example.com") == {"viewing", "remote_control"}
    grants.set("sam@example.com", "viewing", False)
    assert grants.get("sam@example.com") == set()


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        '{"t":"move","x":"1","y":0}',
        '{"t":"move","x":1e999,"y":0}',
        '{"t":"down","b":"back","x":0,"y":0}',
        '{"t":"shell","cmd":"calc"}',
        "x" * 1000,
    ],
)
def test_junk_is_ignored(raw):
    target, injector = dispatcher(controlling_gate())
    assert not target.handle(raw)
    assert injector.events == []


def test_coordinates_across_monitors():
    desktop = Rect(-1280, 0, 3200, 1080)  # a second monitor to the left
    left, main = Rect(-1280, 0, 1280, 1024), Rect(0, 0, 1920, 1080)
    assert to_absolute(0, 0, left, desktop) == (0, 0)
    assert to_absolute(1, 1, main, desktop) == (65535, 65535)
    x, _ = to_absolute(0, 0, main, desktop)
    assert abs(x - round(1280 * 65535 / 3199)) <= 1
    assert to_absolute(5, -3, main, desktop) == to_absolute(1, 0, main, desktop)


def test_scrolling_down_is_a_negative_windows_wheel():
    target, injector = dispatcher(controlling_gate())
    send(target, t="wheel", x=0.5, y=0.5, dx=0, dy=100)
    assert injector.events[-1] == ("mouse", WHEEL, 0, 0, -100)


def test_typing_sends_characters_but_shortcuts_send_keys():
    injector = FakeInjector()
    keyboard = Keyboard(injector)
    keyboard.key("KeyA", "a", True)
    assert injector.events == [("key", 0, ord("a"), UNICODE), ("key", 0, ord("a"), UNICODE | KEYUP)]

    injector.events.clear()
    keyboard.key("ControlLeft", "Control", True)
    keyboard.key("KeyC", "c", True)
    keyboard.key("KeyC", "c", False)
    keyboard.key("ControlLeft", "Control", False)
    assert [(e[1], e[3]) for e in injector.events] == [(0xA2, 0), (0x43, 0), (0x43, KEYUP), (0xA2, KEYUP)]

    injector.events.clear()
    keyboard.key("ArrowLeft", "ArrowLeft", True)
    assert injector.events == [("key", 0x25, 0, EXTENDED)]


def test_emoji_is_sent_as_two_utf16_units():
    injector = FakeInjector()
    Keyboard(injector).key("", "\U0001f600", True)
    assert [e[2] for e in injector.events] == [0xD83D, 0xDE00, 0xD83D, 0xDE00]


def test_video_sizes_keep_the_shape_and_never_grow():
    assert scaled_size(1366, 768, 1080) == (1366, 768)
    assert scaled_size(2560, 1440, 720) == (1280, 720)
    assert scaled_size(1366, 768, 480) == (854, 480)
    assert height_for_bitrate(500_000) == 480 and height_for_bitrate(None) == 2160


def test_plain_http_is_only_accepted_for_this_computer():
    assert normalize_server_url("http://localhost:8100/") == "http://localhost:8100"
    assert normalize_server_url("my.example.com") == "https://my.example.com"
    with pytest.raises(ValueError):
        normalize_server_url("http://my.example.com")
