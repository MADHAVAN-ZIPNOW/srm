"""End-to-end check against a RUNNING server, playing both the friend's device and the viewer.

    docker compose --profile test run --rm --build tests python scripts/smoke_test.py http://api:8000

It creates two throwaway accounts in that server's database. No video is involved yet.
"""

import json
import secrets
import sys

import httpx
from websockets.sync.client import connect

base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
api = httpx.Client(base_url=base + "/api/v1", timeout=15)
socket_url = base.replace("http", "ws", 1) + "/ws/signaling"


def step(text: str) -> None:
    print("OK  " + text)


def call(method: str, path: str, expected: int, **kwargs):
    response = api.request(method, path, **kwargs)
    assert response.status_code == expected, f"{method} {path}: {response.status_code} {response.text}"
    return response.json() if response.content else None


def account(role: str) -> dict:
    name = f"smoke-{role}-{secrets.token_hex(4)}"
    body = {"username": name, "email": f"{name}@example.com", "password": secrets.token_urlsafe(16)}
    call("POST", "/auth/register", 201, json=body)
    token = call("POST", "/auth/login", 200, json={**body, "client": "desktop"})["access_token"]
    return {"Authorization": f"Bearer {token}"}


def receive(socket, message_type: str) -> dict:
    for _ in range(10):
        message = json.loads(socket.recv(timeout=10))
        if message["type"] == message_type:
            return message
    raise AssertionError(f"never received {message_type}")


def send(socket, **message) -> None:
    socket.send(json.dumps(message))


friend, viewer = account("friend"), account("viewer")
step("two accounts registered and signed in")

device = call("POST", "/devices", 201, headers=friend,
              json={"device_name": "Smoke laptop", "operating_system": "Windows 11"})
agent = {"Authorization": f"Device {device['id']}:{device['device_secret']}"}
code = call("POST", "/device/pairing-codes", 201, headers=agent)["code"]
call("POST", "/pairing/claim", 200, headers=viewer, json={"code": code})
viewer_id = call("GET", "/device/viewers", 200, headers=agent)[0]["id"]
for permission in ("viewing", "recording", "remote_control"):
    call("PUT", f"/device/viewers/{viewer_id}/permissions/{permission}", 204, headers=agent)
step("device registered, paired, three permissions granted by the device")

with connect(socket_url) as device_socket, connect(socket_url) as viewer_socket:
    send(device_socket, type="auth", role="device", device_id=device["id"], device_secret=device["device_secret"])
    receive(device_socket, "auth-ok")
    send(viewer_socket, type="auth", role="viewer", access_token=viewer["Authorization"].split()[1])
    receive(viewer_socket, "auth-ok")

    session = call("POST", "/sessions", 201, headers=viewer, json={"device_id": device["id"]})["id"]
    receive(device_socket, "consent-request")
    send(device_socket, type="offer", session_id=session, sdp="too-early")
    receive(device_socket, "error")
    step("offer refused before the friend clicked Allow")

    send(device_socket, type="consent-response", session_id=session, allow=True)
    receive(viewer_socket, "session-started")
    receive(device_socket, "session-started")
    send(device_socket, type="offer", session_id=session, sdp="smoke-offer")
    assert receive(viewer_socket, "offer")["sdp"] == "smoke-offer"
    send(viewer_socket, type="answer", session_id=session, sdp="smoke-answer")
    assert receive(device_socket, "answer")["sdp"] == "smoke-answer"
    step("consent given; offer and answer relayed")

    send(viewer_socket, type="control", session_id=session, enabled=True)
    receive(device_socket, "control")
    send(viewer_socket, type="start-recording", session_id=session)
    receive(device_socket, "recording-started")
    send(viewer_socket, type="stop-recording", session_id=session)
    receive(device_socket, "recording-stopped")
    step("remote control and recording announced to the device")

    call("POST", "/device/stop-sharing", 204, headers=agent)
    receive(viewer_socket, "session-ended")
    receive(device_socket, "session-ended")
    send(viewer_socket, type="control", session_id=session, enabled=True)
    receive(viewer_socket, "error")
    step("emergency stop ended the session and blocked further commands")

print("\nAll smoke checks passed.")
