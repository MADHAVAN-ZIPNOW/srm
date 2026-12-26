"""Authorisation and bookkeeping for recordings.

The viewer's browser does the actual recording. It may start only after the server
says `recording-started`, and the same message switches on the device's indicator.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RecordingSession, SharingSession, utcnow
from app.services import audit, permissions
from app.websocket.hub import hub


async def _tell_both(session: SharingSession, message: dict) -> None:
    await hub.send("device", session.device_id, message)
    await hub.send("viewer", session.viewer_user_id, message)


async def start(db: AsyncSession, session: SharingSession) -> str | None:
    """`session` must be row-locked and active. Returns why not, or None when started."""
    viewer = await permissions.viewer_row(db, session.device_id, session.viewer_user_id, lock=True)
    if not permissions.allowed(viewer, "recording"):
        await db.rollback()
        return "Recording is not permitted"
    if hub.get("device", session.device_id) is None:
        await db.rollback()
        return "The device is not connected, so it cannot show that it is being recorded"

    recording = RecordingSession(id=uuid.uuid4(), sharing_session_id=session.id)
    db.add(recording)
    audit.record(
        db,
        "recording.started",
        user_id=session.viewer_user_id,
        device_id=session.device_id,
        detail={"recording_id": str(recording.id), "session_id": str(session.id)},
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return "A recording is already running"
    await _tell_both(
        session,
        {"type": "recording-started", "session_id": str(session.id), "recording_id": str(recording.id)},
    )
    return None


async def stop(db: AsyncSession, session: SharingSession, reason: str, status: str = "stopped") -> bool:
    """Stops the session's running recording, if any."""
    recording = await db.scalar(
        select(RecordingSession)
        .where(RecordingSession.sharing_session_id == session.id, RecordingSession.recording_status == "recording")
        .with_for_update()
    )
    if recording is None:
        # Commit, not rollback: rollback would expire the caller's session object.
        await db.commit()
        return False
    recording.recording_status = status
    recording.stop_reason = reason
    recording.ended_at = utcnow()
    audit.record(
        db,
        "recording.stopped",
        user_id=session.viewer_user_id,
        device_id=session.device_id,
        detail={"recording_id": str(recording.id), "reason": reason},
    )
    await db.commit()
    await _tell_both(
        session,
        {
            "type": "recording-stopped",
            "session_id": str(session.id),
            "recording_id": str(recording.id),
            "reason": reason,
        },
    )
    return True
