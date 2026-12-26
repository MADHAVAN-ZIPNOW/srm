"""The real agent, real screen capture, real WebRTC, against the running server.

The viewer side is played by aiortc. Input goes to a recorder, so nothing is typed or
clicked on this computer. No frame is saved.
"""

import asyncio
import json
import secrets

import httpx
import pytest
from aiortc import RTCPeerConnection, RTCSessionDescription
from websockets.asyncio.client import connect

from app.agent import Agent
from app.authentication import Api
from app.config import Settings
from app.screen_capture import ScreenCapture
from app.webrtc_client import new_event_loop
from app.windows_api import enable_dpi_awareness, list_monitors, virtual_desktop
from test_safety_and_input import FakeInjector

SERVER = "http://localhost:8100"
pytestmark = pytest.mark.e2e


class Everything:
    """The friend ticked all three."""

    def get(self, email):
        return {"viewing", "recording", "remote_control"}


class AutoUi:
    def __init__(self):
        self.allow = True

    async def ask_consent(self, viewer, seconds):
        return self.allow

    def changed(self):
        pass

    def viewer_request(self, viewer):
        pass


async def until(condition, seconds=20):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.05)


async def scenario():
    enable_dpi_awareness()
    async with httpx.AsyncClient(base_url=SERVER + "/api/v1") as http:
        name = "e2e" + secrets.token_hex(4)
        account = {"username": name, "email": f"{name}@example.com", "password": secrets.token_urlsafe(16)}
        (await http.post("/auth/register", json=account)).raise_for_status()

        api = Api(SERVER)
        await api.register_device(account["email"], account["password"], "e2e laptop", "Windows")
        login = (await http.post("/auth/login", json={**account, "client": "desktop"})).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        code = (await api.pairing_code())["code"]
        (await http.post("/pairing/claim", json={"code": code}, headers=headers)).raise_for_status()
        viewer_id = (await api.viewers())[0]["id"]
        for permission in ("viewing", "recording", "remote_control"):
            await api.set_permission(viewer_id, permission, True)

        injector = FakeInjector()
        agent = Agent(
            api, Settings(server_url=SERVER), AutoUi(), capture_factory=ScreenCapture,
            injector=injector, monitors=list_monitors, desktop=virtual_desktop, grants=Everything(),
        )  # fmt: skip
        running = asyncio.create_task(agent.run())
        await until(lambda: agent.gate.server_connected)

        pc = RTCPeerConnection()
        channels, tracks, inbox = [], [], []
        pc.on("datachannel", lambda c: (channels.append(c), c.on("message", inbox.append)))
        pc.on("track", tracks.append)

        try:
            async with connect(SERVER.replace("http", "ws") + "/ws/signaling") as socket:

                async def send(**message):
                    await socket.send(json.dumps(message))

                async def receive(kind):
                    async with asyncio.timeout(20):
                        while True:
                            message = json.loads(await socket.recv())
                            assert message["type"] != "error", message
                            if message["type"] == kind:
                                return message

                await send(type="auth", role="viewer", access_token=login["access_token"])
                await receive("auth-ok")
                session = (await http.post("/sessions", json={"device_id": api.device[0]}, headers=headers)).json()
                session_id = session["id"]
                await receive("session-started")
                offer = await receive("offer")
                await pc.setRemoteDescription(RTCSessionDescription(offer["sdp"], "offer"))
                await pc.setLocalDescription(await pc.createAnswer())
                await send(type="answer", session_id=session_id, sdp=pc.localDescription.sdp)

                await until(lambda: tracks and channels and channels[0].readyState == "open")
                monitor = list_monitors()[0].rect
                for _ in range(5):
                    frame = await asyncio.wait_for(tracks[0].recv(), 20)
                assert abs(frame.width / frame.height - monitor.width / monitor.height) < 0.02

                await until(lambda: inbox)
                assert json.loads(inbox[0])["t"] == "monitors"

                # Input before control is switched on does nothing.
                channels[0].send('{"t":"move","x":0.5,"y":0.5}')
                await asyncio.sleep(0.5)
                assert injector.events == []

                await send(type="control", session_id=session_id, enabled=True)
                await until(lambda: agent.gate.may_inject())
                channels[0].send('{"t":"move","x":0.5,"y":0.5}')
                await until(lambda: injector.events)

                await send(type="start-recording", session_id=session_id)
                await until(lambda: agent.gate.recording)
                await send(type="stop-recording", session_id=session_id)
                await until(lambda: not agent.gate.recording)

                # Friend revokes control while connected.
                await api.set_permission(viewer_id, "remote_control", False)
                await until(lambda: not agent.gate.may_inject())
                count = len(injector.events)
                channels[0].send('{"t":"move","x":0.2,"y":0.2}')
                await asyncio.sleep(0.5)
                assert len(injector.events) == count

                await agent.stop_sharing()
                await receive("session-ended")
                assert agent.gate.session_id is None and agent._capture is None

                # A rejected request never starts capture.
                agent.ui.allow = False
                await http.post("/sessions", json={"device_id": api.device[0]}, headers=headers)
                assert (await receive("session-ended"))["status"] == "rejected"
                assert agent._capture is None
        finally:
            await pc.close()
            await agent.shutdown()
            await asyncio.wait_for(running, 10)
            await api.remove_device()


def test_full_session():
    asyncio.run(scenario(), loop_factory=new_event_loop)
