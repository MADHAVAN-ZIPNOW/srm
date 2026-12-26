import base64
import hashlib
import hmac
import time

import pytest
from conftest import PASSWORD, Account, read_until
from starlette.websockets import WebSocketDisconnect

from app.config import get_settings
from app.webrtc.ice import ice_servers


def offer(session_id):
    return {"type": "offer", "session_id": session_id, "sdp": "v=0 test-offer"}


def test_nothing_is_relayed_before_consent(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.request_session().json()["id"]
        assert device.receive_json()["type"] == "consent-request"
        device.send_json(offer(session_id))
        assert device.receive_json()["type"] == "error"
        viewer.send_json({"type": "answer", "session_id": session_id, "sdp": "x"})
        assert viewer.receive_json()["type"] == "error"


def test_viewer_cannot_consent_on_the_friends_behalf(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.request_session().json()["id"]
        device.receive_json()
        viewer.send_json({"type": "consent-response", "session_id": session_id, "allow": True})
        assert viewer.receive_json()["type"] == "error"


def test_full_offer_answer_ice_exchange_after_consent(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        device.send_json(offer(session_id))
        assert viewer.receive_json() == offer(session_id)
        viewer.send_json({"type": "answer", "session_id": session_id, "sdp": "v=0 answer"})
        assert device.receive_json()["sdp"] == "v=0 answer"
        candidate = {"type": "ice-candidate", "session_id": session_id, "candidate": {"candidate": "c"}}
        viewer.send_json(candidate)
        assert device.receive_json() == candidate
        # Only the device may offer video.
        viewer.send_json(offer(session_id))
        assert viewer.receive_json()["type"] == "error"

        history = pair.client.get("/api/v1/sessions", headers=pair.friend.headers).json()
        assert history[0]["consent_timestamp"] is not None


def test_friend_can_reject(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.request_session().json()["id"]
        device.receive_json()
        device.send_json({"type": "consent-response", "session_id": session_id, "allow": False})
        assert viewer.receive_json()["status"] == "rejected"


@pytest.mark.parametrize("how", ["socket", "rest", "viewer_rest", "revoke", "owner_revoke", "remove", "logout"])
def test_every_way_of_ending_stops_relaying(pair, how):
    viewer_id = pair.authorize()
    client = pair.client
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        if how == "socket":
            device.send_json({"type": "stop-session", "session_id": session_id})
        elif how == "rest":
            client.post("/api/v1/device/stop-sharing", headers=pair.device_headers)
        elif how == "viewer_rest":
            client.post(f"/api/v1/sessions/{session_id}/end", headers=pair.viewer.headers)
        elif how == "revoke":
            client.post(f"/api/v1/device/viewers/{viewer_id}/revoke", headers=pair.device_headers)
        elif how == "owner_revoke":
            client.delete(f"/api/v1/devices/{pair.device_id}/viewers/{viewer_id}", headers=pair.friend.headers)
        elif how == "remove":
            client.delete(f"/api/v1/devices/{pair.device_id}", headers=pair.friend.headers)
        else:
            client.post("/api/v1/auth/logout", headers=pair.viewer.headers)

        assert read_until(device, "session-ended")["session_id"] == session_id
        history = client.get("/api/v1/sessions", headers=pair.friend.headers).json()
        assert history[0]["session_status"] == "ended"
        if how != "remove":
            device.send_json(offer(session_id))
            assert device.receive_json()["type"] == "error"


def test_revoked_viewer_cannot_start_again(pair):
    viewer_id = pair.authorize()
    pair.client.post(f"/api/v1/device/viewers/{viewer_id}/revoke", headers=pair.device_headers)
    with pair.viewer_socket(), pair.device_socket():
        assert pair.request_session().status_code == 404


def test_one_session_per_device(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        pair.start_session(device, viewer)
        assert pair.request_session().status_code == 409


def test_offline_device(pair):
    pair.authorize()
    with pair.viewer_socket():
        assert pair.request_session().status_code == 409


def test_outsider_cannot_touch_a_session(pair):
    pair.authorize()
    stranger = Account(pair.client, "stranger")
    with pair.viewer_socket() as viewer, pair.device_socket() as device, pair.viewer_socket(stranger) as other:
        session_id = pair.start_session(device, viewer)
        for message in (
            {"type": "answer", "session_id": session_id, "sdp": "x"},
            {"type": "stop-session", "session_id": session_id},
        ):
            other.send_json(message)
            assert other.receive_json()["type"] == "error"
        ended = pair.client.post(f"/api/v1/sessions/{session_id}/end", headers=stranger.headers)
        assert ended.status_code == 404


def test_short_drop_resumes_without_new_consent(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer:
        with pair.device_socket() as device:
            session_id = pair.start_session(device, viewer)
        assert read_until(viewer, "peer-disconnected")["session_id"] == session_id
        with pair.device_socket() as device:
            assert read_until(device, "session-resumed")["session_id"] == session_id


def test_another_sign_in_cannot_take_over_a_session(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        second = pair.client.post(
            "/api/v1/auth/login",
            json={"email": pair.viewer.email, "password": PASSWORD, "client": "desktop"},
        ).json()
        with pair.client.websocket_connect("/ws/signaling") as intruder:
            intruder.send_json({"type": "auth", "role": "viewer", "access_token": second["access_token"]})
            assert intruder.receive_json() == {"type": "auth-ok", "active_session_ids": []}
            ended = read_until(device, "session-ended")
            assert ended["session_id"] == session_id and ended["reason"] == "viewer_signed_in_elsewhere"


def test_long_drop_ends_the_session(pair, monkeypatch):
    monkeypatch.setattr(get_settings(), "reconnect_grace_seconds", 0.2)
    pair.authorize()
    with pair.viewer_socket() as viewer:
        with pair.device_socket() as device:
            pair.start_session(device, viewer)
        assert read_until(viewer, "session-ended")["reason"] == "device_disconnected"


def test_unanswered_request_expires(pair, monkeypatch):
    monkeypatch.setattr(get_settings(), "consent_timeout_seconds", 1)
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.request_session().json()["id"]
        device.receive_json()
        assert read_until(viewer, "session-ended")["status"] == "expired"
        read_until(device, "session-ended")
        device.send_json({"type": "consent-response", "session_id": session_id, "allow": True})
        assert device.receive_json()["type"] == "error"


@pytest.mark.parametrize(
    "hello",
    [
        {"type": "auth", "role": "viewer", "access_token": "nonsense"},
        {"type": "auth", "role": "device", "device_id": "nope", "device_secret": "x"},
        {"type": "ping"},
        [1, 2],
    ],
)
def test_socket_refuses_bad_credentials(client, hello):
    with client.websocket_connect("/ws/signaling") as socket:
        socket.send_json(hello)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


def test_socket_refuses_a_foreign_origin(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/signaling", headers={"Origin": "https://evil.example"}):
            pass


def test_turn_credentials_are_temporary_and_signed(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "turn_urls", "turn:turn.example.com:3478")
    monkeypatch.setattr(settings, "turn_shared_secret", "shared")
    turn = ice_servers("abc")[-1]
    expires, label = turn["username"].split(":")
    assert label == "abc" and int(expires) > time.time()
    expected = hmac.new(b"shared", turn["username"].encode(), hashlib.sha1).digest()
    assert turn["credential"] == base64.b64encode(expected).decode()
