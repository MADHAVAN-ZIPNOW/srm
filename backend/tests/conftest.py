"""Tests run against a real PostgreSQL database that has been migrated with Alembic."""

import asyncio
import contextlib
import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.main import app
from app.security import rate_limit

PASSWORD = "correct-horse-battery"
_counter = itertools.count()


async def _truncate() -> None:
    url = get_settings().database_url
    assert url.rsplit("/", 1)[-1] == "test", "Refusing to wipe a database that is not the test database"
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE users, devices, audit_logs CASCADE"))
    await engine.dispose()


@pytest.fixture
def client():
    asyncio.run(_truncate())
    rate_limit.reset()
    with TestClient(app) as test_client:
        yield test_client


class Account:
    def __init__(self, client: TestClient, name: str):
        self.email = f"{name}{next(_counter)}@example.com"
        self.username = self.email.split("@")[0]
        response = client.post(
            "/api/v1/auth/register",
            json={"username": self.username, "email": self.email, "password": PASSWORD},
        )
        assert response.status_code == 201, response.text
        login = client.post(
            "/api/v1/auth/login", json={"email": self.email, "password": PASSWORD, "client": "desktop"}
        ).json()
        self.token = login["access_token"]
        self.refresh_token = login["refresh_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}


class Pair:
    """A friend with a registered device, and a viewer."""

    def __init__(self, client: TestClient):
        self.client = client
        self.friend = Account(client, "friend")
        self.viewer = Account(client, "viewer")
        registered = client.post(
            "/api/v1/devices",
            json={"device_name": "Friend laptop", "operating_system": "Windows 11"},
            headers=self.friend.headers,
        ).json()
        self.device_id = registered["id"]
        self.device_secret = registered["device_secret"]
        self.device_headers = {"Authorization": f"Device {self.device_id}:{self.device_secret}"}

    def pairing_code(self) -> str:
        return self.client.post("/api/v1/device/pairing-codes", headers=self.device_headers).json()["code"]

    def claim(self, code: str, account: Account | None = None):
        return self.client.post(
            "/api/v1/pairing/claim", json={"code": code}, headers=(account or self.viewer).headers
        )

    def request_access(self) -> str:
        """The viewer enters a code; nothing is granted yet."""
        assert self.claim(self.pairing_code()).status_code == 200
        return self.client.get("/api/v1/device/viewers", headers=self.device_headers).json()[0]["id"]

    def permission(self, method: str, viewer_id: str, name: str):
        url = f"/api/v1/device/viewers/{viewer_id}/permissions/{name}"
        return self.client.request(method, url, headers=self.device_headers)

    def authorize(self, *extra: str) -> str:
        viewer_id = self.request_access()
        for name in ("viewing", *extra):
            assert self.permission("PUT", viewer_id, name).status_code == 204
        return viewer_id

    @contextlib.contextmanager
    def device_socket(self):
        with self.client.websocket_connect("/ws/signaling") as socket:
            socket.send_json(
                {"type": "auth", "role": "device", "device_id": self.device_id, "device_secret": self.device_secret}
            )
            assert socket.receive_json()["type"] == "auth-ok"
            yield socket

    @contextlib.contextmanager
    def viewer_socket(self, account: Account | None = None):
        with self.client.websocket_connect("/ws/signaling") as socket:
            socket.send_json({"type": "auth", "role": "viewer", "access_token": (account or self.viewer).token})
            assert socket.receive_json()["type"] == "auth-ok"
            yield socket

    def request_session(self):
        return self.client.post("/api/v1/sessions", json={"device_id": self.device_id}, headers=self.viewer.headers)

    def start_session(self, device, viewer) -> str:
        response = self.request_session()
        assert response.status_code == 201, response.text
        session_id = response.json()["id"]
        assert device.receive_json()["type"] == "consent-request"
        device.send_json({"type": "consent-response", "session_id": session_id, "allow": True})
        assert viewer.receive_json()["type"] == "session-started"
        assert device.receive_json()["type"] == "session-started"
        return session_id


@pytest.fixture
def pair(client):
    return Pair(client)


def read_until(socket, message_type: str) -> dict:
    for _ in range(20):
        message = socket.receive_json()
        if message["type"] == message_type:
            return message
    raise AssertionError(f"Never received {message_type}")
