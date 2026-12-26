import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import or_, select

from app.models import Device, RecordingSession, SharingSession
from app.schemas.devices import RecordingFileIn, RecordingOut
from app.security.dependencies import CurrentLogin, Db

router = APIRouter(prefix="/recordings", tags=["recordings"])


@router.get("", response_model=list[RecordingOut])
async def list_recordings(login: CurrentLogin, db: Db):
    """Recordings I made, and recordings made of devices I own."""
    query = (
        select(RecordingSession)
        .join(SharingSession, SharingSession.id == RecordingSession.sharing_session_id)
        .join(Device, Device.id == SharingSession.device_id)
        .where(or_(SharingSession.viewer_user_id == login.user.id, Device.user_id == login.user.id))
        .order_by(RecordingSession.started_at.desc())
        .limit(100)
    )
    return (await db.scalars(query)).all()


@router.put("/{recording_id}/file", response_model=RecordingOut)
async def report_saved_file(recording_id: uuid.UUID, body: RecordingFileIn, login: CurrentLogin, db: Db):
    """The viewer's browser reports the file it saved. Works after the session has ended."""
    recording = await db.scalar(
        select(RecordingSession)
        .join(SharingSession, SharingSession.id == RecordingSession.sharing_session_id)
        .where(RecordingSession.id == recording_id, SharingSession.viewer_user_id == login.user.id)
    )
    if recording is None:
        raise HTTPException(404, "Recording not found")
    if recording.recording_status == "recording":
        raise HTTPException(409, "Stop the recording first")
    recording.file_path = body.file_name
    recording.file_size = body.file_size
    await db.commit()
    return recording
