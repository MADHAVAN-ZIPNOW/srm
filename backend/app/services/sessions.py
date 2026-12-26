"""The session lifecycle. Every state change goes through here.

pending_consent --allow--> active --> ended
       |--reject--> rejected
       |--timeout--> expired
"""

import asyncio
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import SessionLocal
from app.models import OPEN_STATUSES, Device, SharingSession, User, utcnow
from app.services import audit, permissions, recordings
from app.webrtc.ice import ice_servers
from app.websocket.hub import Role, hub


async def request_session(
    db: AsyncSession, viewer: User, login_id: uuid.UUID, device_id: uuid.UUID, ip: str
) -> SharingSession:
    device = await db.get(Device, device_id)
    grant = await permissions.viewer_row(db, device_id, viewer.id)
    # Same answer for "no such device" and "not yours", so ids cannot be probed.
    if device is None or device.removed_at or not permissions.allowed(grant, "viewing"):
        raise HTTPException(404, "Device not found")
    if hub.get("device", device_id) is None:
        raise HTTPException(409, "Device is offline")
    connection = hub.get("viewer", viewer.id)
    if connection is None or connection.family_id != login_id:
        raise HTTPException(409, "Open the signaling connection before requesting a session")

    session = SharingSession(
        id=uuid.uuid4(),
        device_id=device_id,
        viewer_user_id=viewer.id,
        viewer_login_id=login_id,
        expires_at=utcnow() + timedelta(seconds=get_settings().consent_timeout_seconds),
    )
    db.add(session)
    audit.record(db, "session.requested", user_id=viewer.id, device_id=device_id, ip=ip)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "This device already has a session in progress") from None

    await hub.send(
        "device",
        device_id,
        {
            "type": "consent-request",
            "session_id": str(session.id),
            "viewer": {"username": viewer.username, "email": viewer.email},
            "expires_at": session.expires_at.isoformat(),
        },
    )
    return session


async def locked(db: AsyncSession, session_id: uuid.UUID) -> SharingSession | None:
    return await db.scalar(
        select(SharingSession)
        .where(SharingSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def respond_to_consent(db: AsyncSession, device_id: uuid.UUID, session_id: uuid.UUID, allow: bool) -> bool:
    """Called only from the device's own authenticated connection."""
    session = await locked(db, session_id)
    if session is None or session.device_id != device_id or session.session_status != "pending_consent":
        await db.rollback()
        return False
    if session.expires_at <= utcnow():
        await finish(db, session, "consent_timeout", status="expired")
        return False
    if not allow:
        await finish(db, session, "rejected_by_device", status="rejected")
        return True
    grant = await permissions.viewer_row(db, device_id, session.viewer_user_id, lock=True)
    if not permissions.allowed(grant, "viewing"):
        await finish(db, session, "access_revoked")
        return False

    now = utcnow()
    session.session_status = "active"
    session.consent_timestamp = session.started_at = now
    session.expires_at = now + timedelta(minutes=get_settings().session_max_minutes)
    audit.record(db, "session.consented", device_id=device_id, detail={"session_id": str(session_id)})
    await db.commit()
    await announce(db, session, "session-started")
    return True


async def announce(db: AsyncSession, session: SharingSession, message_type: str) -> None:
    granted = permissions.snapshot(await permissions.viewer_row(db, session.device_id, session.viewer_user_id))
    targets: tuple[tuple[Role, uuid.UUID], ...] = (
        ("viewer", session.viewer_user_id),
        ("device", session.device_id),
    )
    for role, principal_id in targets:
        await hub.send(
            role,
            principal_id,
            {
                "type": message_type,
                "session_id": str(session.id),
                "expires_at": session.expires_at.isoformat(),
                "ice_servers": ice_servers(str(session.id)),
                "permissions": granted,
            },
        )


async def finish(db: AsyncSession, session: SharingSession, reason: str, status: str = "ended") -> None:
    session.session_status = status
    session.ended_at = utcnow()
    session.end_reason = reason
    audit.record(
        db,
        f"session.{status}",
        user_id=session.viewer_user_id,
        device_id=session.device_id,
        detail={"session_id": str(session.id), "reason": reason},
    )
    await db.commit()
    # A recording never outlives its session.
    await recordings.stop(db, session, reason, status="interrupted")
    message = {"type": "session-ended", "session_id": str(session.id), "status": status, "reason": reason}
    await hub.send("device", session.device_id, message)
    await hub.send("viewer", session.viewer_user_id, message)


async def end_matching(db: AsyncSession, reason: str, *conditions) -> int:
    """Ends every open session that matches. Safe to call when there are none."""
    query = select(SharingSession.id).where(SharingSession.session_status.in_(OPEN_STATUSES), *conditions)
    ended = 0
    for session_id in (await db.scalars(query)).all():
        session = await locked(db, session_id)
        if session and session.session_status in OPEN_STATUSES:
            await finish(db, session, reason)
            ended += 1
        else:
            await db.rollback()
    return ended


async def expire_overdue() -> None:
    async with SessionLocal() as db:
        query = select(SharingSession.id).where(
            SharingSession.session_status.in_(OPEN_STATUSES), SharingSession.expires_at <= utcnow()
        )
        for session_id in (await db.scalars(query)).all():
            session = await locked(db, session_id)
            if session and session.session_status in OPEN_STATUSES and session.expires_at <= utcnow():
                pending = session.session_status == "pending_consent"
                await finish(
                    db,
                    session,
                    "consent_timeout" if pending else "max_duration",
                    status="expired" if pending else "ended",
                )
            else:
                await db.rollback()


async def sweep_forever(interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await expire_overdue()
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Session sweep failed")
