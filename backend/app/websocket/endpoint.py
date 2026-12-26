"""The signaling WebSocket. It carries connection setup only; video never passes through here."""

import asyncio
import json
import logging
import time
import uuid
from collections import deque

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import OPEN_STATUSES, Device, SharingSession, utcnow
from app.security.dependencies import authenticate_access_token, authenticate_device
from app.services import audit, permissions, recordings, sessions
from app.webrtc import messages
from app.websocket.hub import CLOSE_IDLE, CLOSE_POLICY, CLOSE_UNAUTHORIZED, Connection, Role, hub

router = APIRouter()
log = logging.getLogger(__name__)

MESSAGES_PER_10_SECONDS = 200


@router.websocket("/ws/signaling")
async def signaling(websocket: WebSocket) -> None:
    # Browsers always send Origin; the desktop client sends none.
    origin = websocket.headers.get("origin")
    if origin and origin not in get_settings().origin_list:
        await websocket.close(CLOSE_POLICY)
        return
    await websocket.accept()
    connection = await _authenticate(websocket)
    if connection is None:
        await websocket.close(CLOSE_UNAUTHORIZED)
        return

    if connection.role == "viewer":
        # A different sign-in never inherits a session the friend allowed for another one.
        # Done before registering, so the browser that was watching is the one told.
        async with SessionLocal() as db:
            await sessions.end_matching(
                db,
                "viewer_signed_in_elsewhere",
                _own_sessions("viewer", connection.principal_id),
                SharingSession.viewer_login_id != connection.family_id,
            )
    await hub.register(connection)
    try:
        await _on_connected(connection)
        await _receive_loop(connection)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("Signaling connection failed")
    finally:
        if hub.unregister(connection):
            # Stopping recordings and warning the peer must finish even if this task is being cancelled.
            with anyio.CancelScope(shield=True):
                await _on_disconnected(connection)


async def _authenticate(websocket: WebSocket) -> Connection | None:
    """The first message carries the credentials, which keeps them out of URLs and access logs."""
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), get_settings().ws_auth_timeout_seconds)
        hello = json.loads(raw)
        if hello.get("type") != "auth":
            return None
        async with SessionLocal() as db:
            if hello.get("role") == "viewer":
                login = await authenticate_access_token(db, str(hello.get("access_token", "")))
                return Connection(websocket, "viewer", login.user.id, login.family_id) if login else None
            if hello.get("role") == "device":
                device = await authenticate_device(
                    db, str(hello.get("device_id", "")), str(hello.get("device_secret", ""))
                )
                return Connection(websocket, "device", device.id) if device else None
    except (TimeoutError, WebSocketDisconnect, ValueError, KeyError, AttributeError):
        return None
    return None


def _own_sessions(role: Role, principal_id: uuid.UUID):
    column = SharingSession.device_id if role == "device" else SharingSession.viewer_user_id
    return column == principal_id


def _peer_of(role: Role, session: SharingSession) -> tuple[Role, uuid.UUID]:
    if role == "device":
        return "viewer", session.viewer_user_id
    return "device", session.device_id


async def _set_device_status(device_id: uuid.UUID, status: str) -> None:
    async with SessionLocal() as db:
        device = await db.get(Device, device_id)
        if device:
            device.status = status
            device.last_seen = utcnow()
            await db.commit()


async def _on_connected(connection: Connection) -> None:
    role, principal_id = connection.role, connection.principal_id
    hub.cancel_grace(role, principal_id)
    if role == "device":
        await _set_device_status(principal_id, "online")
    async with SessionLocal() as db:
        open_sessions = (
            await db.scalars(
                select(SharingSession).where(
                    _own_sessions(role, principal_id), SharingSession.session_status.in_(OPEN_STATUSES)
                )
            )
        ).all()
    # A client must stop any capture or playback for a session that is not listed here.
    await connection.send(
        {"type": "auth-ok", "active_session_ids": [str(s.id) for s in open_sessions if s.session_status == "active"]}
    )
    for session in open_sessions:
        if session.session_status == "active":
            async with SessionLocal() as db:
                # A replaced connection has lost its recorder, so close that recording.
                await recordings.stop(db, session, f"{role}_reconnected", status="interrupted")
                await sessions.announce(db, session, "session-resumed")


async def _on_disconnected(connection: Connection) -> None:
    role, principal_id = connection.role, connection.principal_id
    if role == "device":
        await _set_device_status(principal_id, "offline")
    async with SessionLocal() as db:
        # Nobody can answer a consent prompt that is no longer on screen.
        await sessions.end_matching(
            db,
            f"{role}_disconnected",
            _own_sessions(role, principal_id),
            SharingSession.session_status == "pending_consent",
        )
        active = (
            await db.scalars(
                select(SharingSession).where(
                    _own_sessions(role, principal_id), SharingSession.session_status == "active"
                )
            )
        ).all()
    if not active:
        return
    for session in active:
        # Without both sides connected there is no reliable indicator or way to revoke.
        async with SessionLocal() as db:
            await recordings.stop(db, session, f"{role}_disconnected", status="interrupted")
        await hub.send(*_peer_of(role, session), {"type": "peer-disconnected", "session_id": str(session.id)})
    hub.cancel_grace(role, principal_id)
    hub.grace_tasks[(role, principal_id)] = asyncio.create_task(_end_after_grace(role, principal_id))


async def _end_after_grace(role: Role, principal_id: uuid.UUID) -> None:
    await asyncio.sleep(get_settings().reconnect_grace_seconds)
    hub.grace_tasks.pop((role, principal_id), None)
    if hub.get(role, principal_id) is None:
        async with SessionLocal() as db:
            await sessions.end_matching(db, f"{role}_disconnected", _own_sessions(role, principal_id))


async def _receive_loop(connection: Connection) -> None:
    recent: deque[float] = deque(maxlen=MESSAGES_PER_10_SECONDS)
    while True:
        try:
            raw = await asyncio.wait_for(connection.websocket.receive_text(), get_settings().ws_idle_timeout_seconds)
        except TimeoutError:
            await connection.close(CLOSE_IDLE)
            return
        now = time.monotonic()
        if len(recent) == recent.maxlen and now - recent[0] < 10:
            await connection.close(CLOSE_POLICY)
            return
        recent.append(now)
        # Removed, revoked or replaced connections lose the right to act immediately.
        if hub.get(connection.role, connection.principal_id) is not connection:
            return
        try:
            message = messages.client_message.validate_json(raw)
        except ValidationError:
            await connection.send({"type": "error", "detail": "Invalid message"})
            continue
        await _handle(connection, message)


async def _control_or_record(db, connection: Connection, message) -> str | None:
    """Checks the permission in the database on every request. Returns why it was refused."""
    session = await sessions.locked(db, message.session_id)
    own_id = None if session is None else (
        session.device_id if connection.role == "device" else session.viewer_user_id
    )
    if own_id != connection.principal_id or session.session_status != "active" or session.expires_at <= utcnow():
        return "Not allowed for this session"

    if isinstance(message, messages.StopRecording):  # either side may stop
        return None if await recordings.stop(db, session, f"stopped_by_{connection.role}") else "Not recording"
    if connection.role != "viewer":
        return "Only the viewer can ask for this"
    if isinstance(message, messages.StartRecording):
        return await recordings.start(db, session)

    grant = await permissions.viewer_row(db, session.device_id, session.viewer_user_id)
    if message.enabled and not permissions.allowed(grant, "remote_control"):
        return "Remote control is not permitted"
    audit.record(
        db,
        "control.enabled" if message.enabled else "control.disabled",
        user_id=session.viewer_user_id,
        device_id=session.device_id,
        detail={"session_id": str(session.id)},
    )
    await db.commit()
    state = message.model_dump(mode="json")
    await hub.send("device", session.device_id, state)
    await hub.send("viewer", session.viewer_user_id, state)
    return None


async def _handle(connection: Connection, message) -> None:
    if isinstance(message, messages.Ping):
        if connection.role == "device":
            await _set_device_status(connection.principal_id, "online")
        await connection.send({"type": "pong"})
        return

    async def refuse() -> None:
        await connection.send(
            {"type": "error", "session_id": str(message.session_id), "detail": "Not allowed for this session"}
        )

    async with SessionLocal() as db:
        if isinstance(message, messages.ConsentResponse):
            if connection.role != "device" or not await sessions.respond_to_consent(
                db, connection.principal_id, message.session_id, message.allow
            ):
                await refuse()
            return

        if isinstance(message, messages.StopSession):
            ended = await sessions.end_matching(
                db,
                f"stopped_by_{connection.role}",
                SharingSession.id == message.session_id,
                _own_sessions(connection.role, connection.principal_id),
            )
            if not ended:
                await refuse()
            return

        if isinstance(message, messages.Control | messages.StartRecording | messages.StopRecording):
            if problem := await _control_or_record(db, connection, message):
                await connection.send({"type": "error", "session_id": str(message.session_id), "detail": problem})
            return

        session = await db.get(SharingSession, message.session_id)

    # Relay. Nothing is forwarded unless the device consented to this very session.
    allowed_sender = messages.RELAY_SENDERS[message.type]
    own_id = None if session is None else (
        session.device_id if connection.role == "device" else session.viewer_user_id
    )
    if (
        own_id != connection.principal_id
        or session.session_status != "active"
        or session.expires_at <= utcnow()
        or allowed_sender not in (None, connection.role)
    ):
        await refuse()
        return
    await hub.send(*_peer_of(connection.role, session), message.model_dump(mode="json"))
