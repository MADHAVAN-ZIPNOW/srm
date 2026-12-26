"""Routes used by the Windows client itself, authenticated with the device secret."""

import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import update

from app.config import get_settings
from app.models import PairingCode, SharingSession, utcnow
from app.schemas.devices import PairingCodeOut, ViewerOut
from app.security.dependencies import ClientIp, CurrentDevice, Db
from app.security.rate_limit import check_rate
from app.security.tokens import new_pairing_code, sha256
from app.services import audit, sessions, viewers
from app.websocket.hub import hub

router = APIRouter(prefix="/device", tags=["device client"])

Permission = Literal["viewing", "recording", "remote_control"]


@router.post("/pairing-codes", response_model=PairingCodeOut, status_code=201)
async def create_pairing_code(device: CurrentDevice, db: Db, ip: ClientIp):
    check_rate(f"pair-code:{device.id}", 10, 600)
    # Only the newest code works.
    await db.execute(
        update(PairingCode)
        .where(PairingCode.device_id == device.id, PairingCode.used_at.is_(None))
        .values(used_at=utcnow())
    )
    code = new_pairing_code()
    expires_at = utcnow() + timedelta(minutes=get_settings().pairing_code_minutes)
    db.add(PairingCode(device_id=device.id, code_hash=sha256(code), expires_at=expires_at))
    audit.record(db, "pairing.code_created", device_id=device.id, ip=ip)
    await db.commit()
    return PairingCodeOut(code=f"{code[:4]}-{code[4:]}", expires_at=expires_at)


@router.get("/viewers", response_model=list[ViewerOut])
async def list_viewers(device: CurrentDevice, db: Db):
    return await viewers.viewers_of(db, device.id)


@router.put("/viewers/{viewer_id}/permissions/{permission}", status_code=204)
async def grant_permission(
    viewer_id: uuid.UUID, permission: Permission, device: CurrentDevice, db: Db, ip: ClientIp
):
    await viewers.grant(db, device.id, viewer_id, permission, ip)


@router.delete("/viewers/{viewer_id}/permissions/{permission}", status_code=204)
async def revoke_permission(
    viewer_id: uuid.UUID, permission: Permission, device: CurrentDevice, db: Db, ip: ClientIp
):
    await viewers.revoke(db, device.id, viewer_id, permission, ip)


@router.post("/viewers/{viewer_id}/reject", status_code=204)
async def reject(viewer_id: uuid.UUID, device: CurrentDevice, db: Db, ip: ClientIp):
    await viewers.reject(db, device.id, viewer_id, ip)


@router.post("/viewers/{viewer_id}/revoke", status_code=204)
async def revoke_all(viewer_id: uuid.UUID, device: CurrentDevice, db: Db, ip: ClientIp):
    await viewers.revoke_viewer(db, device.id, viewer_id, ip)


@router.delete("", status_code=204)
async def remove_this_device(device: CurrentDevice, db: Db, ip: ClientIp):
    """Uninstall: the laptop removes itself and every session with it."""
    device.removed_at = utcnow()
    device.status = "offline"
    audit.record(db, "device.removed", device_id=device.id, ip=ip)
    await db.commit()
    await sessions.end_matching(db, "device_removed", SharingSession.device_id == device.id)
    await hub.disconnect("device", device.id)


@router.post("/stop-sharing", status_code=204)
async def stop_sharing(device: CurrentDevice, db: Db):
    """Emergency stop's backup path: works even when the WebSocket is down."""
    await sessions.end_matching(db, "stopped_by_device", SharingSession.device_id == device.id)
