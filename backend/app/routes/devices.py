"""Routes used by a signed-in person: their devices, pairing, sessions and audit history."""

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import or_, select

from app.models import AuditLog, AuthorizedViewer, Device, PairingCode, SharingSession, User, utcnow
from app.schemas.devices import (
    AuditOut,
    DeviceIn,
    DeviceOut,
    DeviceRegisteredOut,
    PairingClaimIn,
    PairingClaimOut,
    SessionIn,
    SessionOut,
    ViewerOut,
)
from app.security.dependencies import ClientIp, CurrentLogin, Db
from app.security.rate_limit import check_rate
from app.security.tokens import new_secret, sha256
from app.services import audit, permissions, sessions
from app.services.viewers import revoke_viewer, viewers_of
from app.websocket.hub import hub

router = APIRouter()


@router.post("/devices", response_model=DeviceRegisteredOut, status_code=201, tags=["devices"])
async def register_device(body: DeviceIn, login: CurrentLogin, db: Db, ip: ClientIp):
    check_rate(f"device-register:{login.user.id}", 10, 3600)
    secret = new_secret()
    device = Device(id=uuid.uuid4(), user_id=login.user.id, secret_hash=sha256(secret), **body.model_dump())
    db.add(device)
    await db.flush()
    audit.record(db, "device.registered", user_id=login.user.id, device_id=device.id, ip=ip)
    await db.commit()
    return DeviceRegisteredOut(id=device.id, device_secret=secret)


@router.get("/devices", response_model=list[DeviceOut], tags=["devices"])
async def list_devices(login: CurrentLogin, db: Db):
    rows = (
        await db.execute(
            select(Device, AuthorizedViewer)
            .outerjoin(
                AuthorizedViewer,
                (AuthorizedViewer.device_id == Device.id) & (AuthorizedViewer.viewer_user_id == login.user.id),
            )
            .where(
                Device.removed_at.is_(None),
                or_(Device.user_id == login.user.id, AuthorizedViewer.approval_status.in_(("pending", "approved"))),
            )
            .order_by(Device.created_at)
        )
    ).all()
    result = []
    for device, grant in rows:
        access = grant.approval_status if grant else None
        owner = device.user_id == login.user.id
        result.append(
            DeviceOut(
                id=device.id,
                device_name=device.device_name,
                operating_system=device.operating_system,
                # A pending viewer does not learn whether the device is on.
                status=(
                    "online"
                    if (owner or access == "approved") and hub.get("device", device.id)
                    else "offline"
                ),
                last_seen=device.last_seen if owner or access == "approved" else None,
                created_at=device.created_at,
                is_owner=owner,
                my_access=access,
                my_permissions=permissions.snapshot(grant) if grant else None,
                authorized_viewers=await viewers_of(db, device.id) if owner else [],
            )
        )
    return result


async def _owned_device(db: Db, login: CurrentLogin, device_id: uuid.UUID) -> Device:
    device = await db.get(Device, device_id)
    if device is None or device.removed_at or device.user_id != login.user.id:
        raise HTTPException(404, "Device not found")
    return device


@router.delete("/devices/{device_id}", status_code=204, tags=["devices"])
async def remove_device(device_id: uuid.UUID, login: CurrentLogin, db: Db, ip: ClientIp):
    device = await _owned_device(db, login, device_id)
    device.removed_at = utcnow()
    device.status = "offline"
    audit.record(db, "device.removed", user_id=login.user.id, device_id=device_id, ip=ip)
    await db.commit()
    await sessions.end_matching(db, "device_removed", SharingSession.device_id == device_id)
    await hub.disconnect("device", device_id)


@router.get("/devices/{device_id}/viewers", response_model=list[ViewerOut], tags=["devices"])
async def list_viewers(device_id: uuid.UUID, login: CurrentLogin, db: Db):
    await _owned_device(db, login, device_id)
    return await viewers_of(db, device_id)


@router.delete("/devices/{device_id}/viewers/{viewer_id}", status_code=204, tags=["devices"])
async def remove_viewer(device_id: uuid.UUID, viewer_id: uuid.UUID, login: CurrentLogin, db: Db, ip: ClientIp):
    await _owned_device(db, login, device_id)
    await revoke_viewer(db, device_id, viewer_id, ip)


@router.post("/pairing/claim", response_model=PairingClaimOut, tags=["pairing"])
async def claim_pairing_code(body: PairingClaimIn, login: CurrentLogin, db: Db, ip: ClientIp):
    check_rate(f"pair-ip:{ip}", 10, 600)
    check_rate(f"pair-user:{login.user.id}", 5, 600)
    code = body.code.replace("-", "").replace(" ", "").upper()
    pairing = await db.scalar(
        select(PairingCode)
        .where(PairingCode.code_hash == sha256(code), PairingCode.used_at.is_(None), PairingCode.expires_at > utcnow())
        .with_for_update()
    )
    device = await db.get(Device, pairing.device_id) if pairing else None
    if device is None or device.removed_at:
        audit.record(db, "pairing.failed", user_id=login.user.id, ip=ip)
        await db.commit()
        raise HTTPException(404, "Invalid or expired pairing code")

    pairing.used_at = utcnow()
    viewer = await db.scalar(
        select(AuthorizedViewer).where(
            AuthorizedViewer.device_id == device.id, AuthorizedViewer.viewer_user_id == login.user.id
        )
    )
    if viewer is None:
        viewer = AuthorizedViewer(id=uuid.uuid4(), device_id=device.id, viewer_user_id=login.user.id)
        viewer.approval_status = "pending"
        db.add(viewer)
    elif viewer.approval_status != "approved":
        # Revoking already cleared the permissions, so pairing again starts from nothing.
        viewer.approval_status = "pending"
    audit.record(db, "pairing.claimed", user_id=login.user.id, device_id=device.id, ip=ip)
    await db.commit()
    if viewer.approval_status == "pending":
        user: User = login.user
        await hub.send(
            "device",
            device.id,
            {
                "type": "viewer-request",
                "viewer_id": str(viewer.id),
                "viewer": {"username": user.username, "email": user.email},
            },
        )
    return PairingClaimOut(device_id=device.id, device_name=device.device_name, approval_status=viewer.approval_status)


@router.post("/sessions", response_model=SessionOut, status_code=201, tags=["sessions"])
async def create_session(body: SessionIn, login: CurrentLogin, db: Db, ip: ClientIp):
    check_rate(f"session:{login.user.id}", 10, 60)
    return await sessions.request_session(db, login.user, login.family_id, body.device_id, ip)


def _my_sessions(user_id: uuid.UUID):
    """Sessions I watched, or that were on a device I own."""
    return or_(
        SharingSession.viewer_user_id == user_id,
        SharingSession.device_id.in_(select(Device.id).where(Device.user_id == user_id)),
    )


@router.get("/sessions", response_model=list[SessionOut], tags=["sessions"])
async def list_sessions(login: CurrentLogin, db: Db):
    query = select(SharingSession).where(_my_sessions(login.user.id))
    return (await db.scalars(query.order_by(SharingSession.created_at.desc()).limit(100))).all()


@router.post("/sessions/{session_id}/end", status_code=204, tags=["sessions"])
async def end_session(session_id: uuid.UUID, login: CurrentLogin, db: Db):
    ended = await sessions.end_matching(
        db, "ended_by_user", SharingSession.id == session_id, _my_sessions(login.user.id)
    )
    if not ended:
        raise HTTPException(404, "No open session with that id")


@router.get("/audit-logs", response_model=list[AuditOut], tags=["audit"])
async def audit_logs(login: CurrentLogin, db: Db):
    mine = select(Device.id).where(Device.user_id == login.user.id)
    query = select(AuditLog).where(or_(AuditLog.user_id == login.user.id, AuditLog.device_id.in_(mine)))
    return (await db.scalars(query.order_by(AuditLog.timestamp.desc()).limit(200))).all()
