"""Changing who may do what. Grants come only from the device; anyone who owns it may revoke."""

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OPEN_STATUSES, AuthorizedViewer, SharingSession, User, utcnow
from app.schemas.devices import ViewerOut
from app.services import audit, permissions, recordings, sessions
from app.websocket.hub import hub


async def viewers_of(db: AsyncSession, device_id: uuid.UUID) -> list[ViewerOut]:
    rows = await db.execute(
        select(AuthorizedViewer, User)
        .join(User, User.id == AuthorizedViewer.viewer_user_id)
        .where(AuthorizedViewer.device_id == device_id)
        .order_by(AuthorizedViewer.created_at)
    )
    return [
        ViewerOut(
            id=viewer.id,
            username=user.username,
            email=user.email,
            approval_status=viewer.approval_status,
            viewing_permission=viewer.viewing_permission,
            recording_permission=viewer.recording_permission,
            remote_control_permission=viewer.remote_control_permission,
            approved_at=viewer.approved_at,
            recording_approved_at=viewer.recording_approved_at,
            remote_control_approved_at=viewer.remote_control_approved_at,
        )
        for viewer, user in rows.all()
    ]


async def _viewer_on_device(db: AsyncSession, device_id: uuid.UUID, viewer_id: uuid.UUID) -> AuthorizedViewer:
    viewer = await db.get(AuthorizedViewer, viewer_id, with_for_update=True)
    if viewer is None or viewer.device_id != device_id:
        raise HTTPException(404, "Viewer not found")
    return viewer


def _clear(viewer: AuthorizedViewer) -> None:
    for flag, granted_at in permissions.PERMISSIONS.values():
        setattr(viewer, flag, False)
        setattr(viewer, granted_at, None)


async def grant(db: AsyncSession, device_id: uuid.UUID, viewer_id: uuid.UUID, permission: str, ip: str) -> None:
    viewer = await _viewer_on_device(db, device_id, viewer_id)
    if viewer.approval_status not in ("pending", "approved"):
        raise HTTPException(409, f"Viewer is {viewer.approval_status}. They must pair again.")
    if permission != "viewing" and not viewer.viewing_permission:
        raise HTTPException(409, "Grant viewing first")
    flag, granted_at = permissions.PERMISSIONS[permission]
    if getattr(viewer, flag):
        return
    setattr(viewer, flag, True)
    setattr(viewer, granted_at, utcnow())
    viewer.approval_status = "approved"
    audit.record(db, f"permission.{permission}.granted", user_id=viewer.viewer_user_id, device_id=device_id, ip=ip)
    await db.commit()
    await _apply_to_open_session(db, device_id, viewer.viewer_user_id)


async def revoke(db: AsyncSession, device_id: uuid.UUID, viewer_id: uuid.UUID, permission: str, ip: str) -> None:
    """Revoking viewing revokes everything."""
    if permission == "viewing":
        await revoke_viewer(db, device_id, viewer_id, ip)
        return
    viewer = await _viewer_on_device(db, device_id, viewer_id)
    flag, granted_at = permissions.PERMISSIONS[permission]
    setattr(viewer, flag, False)
    setattr(viewer, granted_at, None)
    audit.record(db, f"permission.{permission}.revoked", user_id=viewer.viewer_user_id, device_id=device_id, ip=ip)
    await db.commit()
    await _apply_to_open_session(db, device_id, viewer.viewer_user_id)


async def _apply_to_open_session(db: AsyncSession, device_id: uuid.UUID, viewer_user_id: uuid.UUID) -> None:
    session_id = await db.scalar(
        select(SharingSession.id).where(
            SharingSession.device_id == device_id,
            SharingSession.viewer_user_id == viewer_user_id,
            SharingSession.session_status == "active",
        )
    )
    session = await sessions.locked(db, session_id) if session_id else None
    if session is None or session.session_status not in OPEN_STATUSES:
        await db.rollback()
        return
    granted = permissions.snapshot(await permissions.viewer_row(db, device_id, viewer_user_id))
    message = {"type": "permissions-changed", "session_id": str(session.id), "permissions": granted}
    await hub.send("device", device_id, message)
    await hub.send("viewer", viewer_user_id, message)
    if not granted["recording"]:
        await recordings.stop(db, session, "permission_revoked", status="interrupted")
    await db.commit()


async def reject(db: AsyncSession, device_id: uuid.UUID, viewer_id: uuid.UUID, ip: str) -> None:
    viewer = await _viewer_on_device(db, device_id, viewer_id)
    if viewer.approval_status != "pending":
        raise HTTPException(409, f"Viewer is already {viewer.approval_status}")
    viewer.approval_status = "rejected"
    audit.record(db, "viewer.rejected", user_id=viewer.viewer_user_id, device_id=device_id, ip=ip)
    await db.commit()


async def revoke_viewer(db: AsyncSession, device_id: uuid.UUID, viewer_id: uuid.UUID, ip: str) -> None:
    viewer = await _viewer_on_device(db, device_id, viewer_id)
    viewer.approval_status = "revoked"
    _clear(viewer)
    audit.record(db, "viewer.revoked", user_id=viewer.viewer_user_id, device_id=device_id, ip=ip)
    await db.commit()
    await sessions.end_matching(
        db,
        "access_revoked",
        SharingSession.device_id == device_id,
        SharingSession.viewer_user_id == viewer.viewer_user_id,
    )
