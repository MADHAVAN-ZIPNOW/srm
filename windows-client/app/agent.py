"""The engine: keeps the server connection and runs sessions. Has no user interface.

Safety rules enforced here:
1. Capture starts only for a session the person at this laptop clicked Allow on.
2. Input is obeyed only while SessionGate.may_inject() is true.
3. Losing the server disables input at once and stops capture after a short grace.
4. A freshly started app ends any session left over from before.
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Protocol

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from app.authentication import Api, ApiError
from app.config import Settings
from app.consent_manager import LocalGrants, SessionGate
from app.input_dispatcher import InputDispatcher
from app.remote_keyboard import Keyboard
from app.remote_mouse import Mouse
from app.webrtc_client import PeerSession, ScreenTrack

log = logging.getLogger(__name__)

SERVER_LOSS_GRACE = 30
PING_SECONDS = 20
SWITCH_INTERVAL = 1.0


def _is_session_id(value) -> bool:
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


class Ui(Protocol):
    async def ask_consent(self, viewer: dict, seconds: float) -> bool: ...

    def changed(self) -> None:
        """The gate or connection state changed; redraw."""

    def viewer_request(self, viewer: dict) -> None: ...


class Agent:
    def __init__(
        self,
        api: Api,
        settings: Settings,
        ui: Ui,
        *,
        capture_factory,
        injector,
        monitors,  # () -> list[Monitor]
        desktop,  # () -> Rect
        grants: LocalGrants,
    ):
        self.api = api
        self.settings = settings
        self.ui = ui
        self.gate = SessionGate()
        self.grants = grants
        self._switching = False
        self._switched_at = float("-inf")
        self.status = "Starting"
        self._capture_factory = capture_factory
        self._injector = injector
        self._monitors = monitors
        self._desktop = desktop
        self._socket = None
        self._peer: PeerSession | None = None
        self._capture = None
        self._dispatcher: InputDispatcher | None = None
        self._ice_servers: list[dict] = []
        self._tasks: set[asyncio.Task] = set()
        self._consent: dict[str, asyncio.Task] = {}
        self._expiry: asyncio.Task | None = None
        self._lock = asyncio.Lock()  # one change to the peer connection at a time
        self._stopping = False

    # ---- connection -------------------------------------------------------

    async def run(self) -> None:
        delay = 1
        fresh = True
        while not self._stopping:
            try:
                if fresh:
                    await self.api.stop_sharing()
                    fresh = False
                url = self.api.base.removesuffix("/api/v1").replace("http", "ws", 1) + "/ws/signaling"
                async with connect(url, max_size=65536, open_timeout=20) as socket:
                    await self._serve(socket)
                    delay = 1
            except (OSError, TimeoutError, WebSocketException, ApiError) as error:
                log.warning("Connection problem: %s", error)
                delay = min(delay * 2, 15)
            finally:
                self._lost_server()
            if not self._stopping:
                await asyncio.sleep(delay)
        await self._teardown()

    async def _serve(self, socket) -> None:
        device_id, secret = self.api.device
        await socket.send(
            json.dumps({"type": "auth", "role": "device", "device_id": device_id, "device_secret": secret})
        )
        hello = json.loads(await asyncio.wait_for(socket.recv(), 15))
        if hello.get("type") != "auth-ok":
            raise ApiError("The server did not accept this device")
        self._socket = socket
        self.gate.server_connected = True
        self._set_status("Connected. Waiting.")
        if self._expiry:
            self._expiry.cancel()
            self._expiry = None
        if self.gate.session_id and self.gate.session_id not in hello.get("active_session_ids", []):
            await self._teardown()
        ping = asyncio.create_task(self._ping(socket))
        try:
            async for raw in socket:
                await self._handle(json.loads(raw))
        except ConnectionClosed as closed:
            if closed.rcvd and closed.rcvd.code == 4401:
                self._stopping = True
                self._set_status("This laptop was removed from the account. Register it again.")
        finally:
            ping.cancel()

    async def _ping(self, socket) -> None:
        while True:
            await asyncio.sleep(PING_SECONDS)
            await socket.send('{"type": "ping"}')
            if self._peer:
                if not self.gate.recording:  # keep the picture size steady while recording
                    self._peer.adapt()

    def _lost_server(self) -> None:
        self._socket = None
        if self.gate.server_connected:
            self.gate.lost_server()
            self._release_input()
        self.gate.server_connected = False
        for task in self._consent.values():
            task.cancel()
        if not self._stopping:
            self._set_status("Connection lost. Retrying.")
            if self.gate.session_id and self._expiry is None:
                self._expiry = asyncio.create_task(self._end_after_grace())

    async def _end_after_grace(self) -> None:
        await asyncio.sleep(SERVER_LOSS_GRACE)
        await self._teardown()
        self._expiry = None

    async def _send(self, message: dict) -> None:
        if self._socket:
            try:
                await self._socket.send(json.dumps(message))
            except WebSocketException:
                pass

    # ---- messages ---------------------------------------------------------

    async def _handle(self, message: dict) -> None:
        kind = message.get("type")
        session_id = message.get("session_id")
        if session_id is not None and not _is_session_id(session_id):
            log.warning("Ignoring a message with a malformed session id")
            return
        if session_id is None and kind in ("consent-request", "session-started", "session-resumed"):
            return
        current = session_id is not None and session_id == self.gate.session_id

        if kind == "consent-request":
            self._consent[session_id] = asyncio.create_task(self._ask(message))
        elif kind in ("session-started", "session-resumed"):
            self._ice_servers = message.get("ice_servers", [])
            if self.gate.start(session_id, message.get("permissions", {})):
                await self._offer()
            else:
                # Never capture for a session nobody here allowed.
                await self._send({"type": "stop-session", "session_id": session_id})
        elif kind == "session-ended":
            if task := self._consent.pop(session_id, None):
                task.cancel()
            if current:
                await self._teardown()
        elif kind == "viewer-request":
            self.ui.viewer_request(message.get("viewer", {}))
        elif not current:
            if kind == "error":
                log.warning("Server: %s", message.get("detail"))
            return
        elif kind == "answer" and self._peer:
            try:
                await self._peer.accept_answer(message["sdp"])
            except Exception:
                log.exception("The viewer's answer could not be used")
        elif kind == "ice-candidate" and self._peer:
            await self._peer.add_candidate(message.get("candidate"))
        elif kind == "request-offer":
            await self._offer()
        elif kind == "quality-request" and self._peer:
            self._peer.track.max_height = message["max_height"]
        elif kind == "control":
            self.gate.set_control(message.get("enabled") is True)
            if not self.gate.control_enabled:
                self._release_input()
        elif kind == "permissions-changed":
            self.gate.set_permissions(message.get("permissions", {}))
            if not self.gate.control_enabled:
                self._release_input()
            if not self.gate.permissions["viewing"]:
                await self._teardown()
        elif kind == "recording-started":
            self.gate.recording = True
        elif kind == "recording-stopped":
            self.gate.recording = False
        self.ui.changed()

    async def _ask(self, message: dict) -> None:
        session_id = message["session_id"]
        viewer = message.get("viewer", {})
        email = str(viewer.get("email", ""))
        ceiling = self.grants.get(email)
        try:
            allow = await self.ui.ask_consent({**viewer, "may": sorted(ceiling)}, 55)
            if allow:
                self.gate.allow(session_id, viewer.get("username", "Someone"), email, ceiling)
            await self._send({"type": "consent-response", "session_id": session_id, "allow": allow})
        finally:
            self._consent.pop(session_id, None)

    # ---- the session ------------------------------------------------------

    def _monitor(self):
        monitors = self._monitors()
        return next((m for m in monitors if m.index == self.settings.monitor), monitors[0])

    def shareable_monitors(self) -> list:
        allowed = set(self.settings.shared_monitors) | {self._monitor().index}
        return [m for m in self._monitors() if m.index in allowed]

    async def _offer(self) -> None:
        async with self._lock:
            await self._close_peer()
            if self.gate.session_id is None:  # stopped while we were waiting
                return
            monitor = self._monitor()
            self._capture = self._capture_factory(monitor.index, self.settings.frames_per_second)
            self._capture.start()
            keyboard = Keyboard(self._injector)
            mouse = Mouse(self._injector, monitor.rect, self._desktop())
            self._dispatcher = InputDispatcher(self.gate, mouse, keyboard)
            track = ScreenTrack(
                self._capture, self.settings.frames_per_second, (monitor.rect.width, monitor.rect.height)
            )
            self._peer = PeerSession(
                track, self._ice_servers, self._on_data, self._on_peer_state, self._announce_monitors
            )
            sdp = await self._peer.create_offer()
            await self._send({"type": "offer", "session_id": self.gate.session_id, "sdp": sdp})
        self._set_status("Sharing your screen")

    def _announce_monitors(self) -> None:
        if self._peer:
            self._peer.send(
                {
                    "t": "monitors",
                    "current": self._monitor().index,
                    "list": [{"index": m.index, "name": m.name} for m in self.shareable_monitors()],
                }
            )

    def _on_data(self, raw: str) -> None:
        if '"select-monitor"' in raw:
            try:
                index = json.loads(raw)["index"]
            except (ValueError, KeyError, TypeError):
                return
            # Only between monitors the person here ticked, one change at a time, at most
            # once a second: a flood of requests must never delay the Stop button.
            if (
                self.gate.session_id
                and not self._switching
                and index != self.settings.monitor
                and time.monotonic() - self._switched_at >= SWITCH_INTERVAL
                and index in [m.index for m in self.shareable_monitors()]
            ):
                self._switching = True
                self._switched_at = time.monotonic()
                self._spawn(self.switch_monitor(index))
        elif self._dispatcher:
            self._dispatcher.handle(raw)

    async def switch_monitor(self, index: int) -> None:
        self.settings.monitor = index
        self._switching = False
        async with self._lock:
            if self._peer:
                # Swap the picture source and keep the connection, so a recording continues.
                self._release_input()
                monitor = self._monitor()
                previous, self._capture = self._capture, self._capture_factory(
                    monitor.index, self.settings.frames_per_second
                )
                self._capture.start()
                self._peer.track.set_capture(self._capture, (monitor.rect.width, monitor.rect.height))
                self._dispatcher.mouse.monitor = monitor.rect
                if previous:
                    previous.stop()
        self._announce_monitors()
        self.ui.changed()

    def _on_peer_state(self, state: str) -> None:
        log.info("Video connection: %s", state)
        if state in ("failed", "disconnected", "closed"):
            self._release_input()

    def _release_input(self) -> None:
        if self._dispatcher:
            self._dispatcher.release_all()

    async def _close_peer(self) -> None:
        self._release_input()
        peer, self._peer = self._peer, None
        capture, self._capture = self._capture, None
        if capture:
            capture.stop()
        if peer:
            await peer.close()

    async def _teardown(self) -> None:
        self._release_input()
        self.gate.end()
        async with self._lock:
            await self._close_peer()
        if self.gate.server_connected:
            self._set_status("Connected. Waiting.")
        self.ui.changed()

    # ---- commands from this laptop's user ----------------------------------

    def halt(self) -> None:
        """Stops the picture and the input right now. Safe to call from the window's thread,
        even if the network thread is busy. `stop_sharing` does the tidying up afterwards."""
        self.gate.control_enabled = False
        self.gate.consented.clear()
        peer, capture = self._peer, self._capture
        if peer:
            peer.track.halted = True
        if capture:
            capture.stop()
        try:
            self._release_input()
        except RuntimeError:  # the network thread was releasing at the same moment
            pass

    def refresh_ceiling(self) -> None:
        """A tick was removed on this laptop: apply it without waiting for the server."""
        if self.gate.session_id:
            self.gate.ceiling &= self.grants.get(self.gate.viewer_email)
            self.gate.set_permissions(self.gate.permissions)
            if not self.gate.control_enabled:
                self._release_input()

    def local_input(self) -> None:
        """The person here touched their mouse: they have priority."""
        already = time.monotonic() - self.gate.local_activity_at < 0.5
        self.gate.local_activity()
        if not already and self.gate.control_enabled:
            try:
                self._release_input()
            except RuntimeError:
                pass

    async def stop_sharing(self) -> None:
        """Emergency stop. Stops capture here first; telling the server comes second."""
        session_id = self.gate.session_id
        for task in self._consent.values():
            task.cancel()
        await self._teardown()
        if session_id:
            await self._send({"type": "stop-session", "session_id": session_id})
        try:
            await self.api.stop_sharing()
        except ApiError as error:
            log.warning("Stopped locally; the server was not reached: %s", error)

    async def shutdown(self) -> None:
        await self.stop_sharing()
        self._stopping = True
        if self._socket:
            await self._socket.close()

    def _spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _set_status(self, status: str) -> None:
        self.status = status
        self.ui.changed()
