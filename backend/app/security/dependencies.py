"""The two kinds of caller: a signed-in person, and a registered device."""

import hmac
import uuid
from typing import Annotated, NamedTuple

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Device, RefreshToken, User, utcnow
from app.security.tokens import decode_access_token, sha256

Db = Annotated[AsyncSession, Depends(get_db)]


class Login(NamedTuple):
    user: User
    family_id: uuid.UUID


async def authenticate_access_token(db: AsyncSession, token: str) -> Login | None:
    decoded = decode_access_token(token)
    if decoded is None:
        return None
    user_id, family_id = decoded
    # Logging out revokes the family, which kills its access tokens immediately.
    alive = await db.scalar(
        select(RefreshToken.id)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > utcnow(),
        )
        .limit(1)
    )
    user = await db.get(User, user_id) if alive else None
    return Login(user, family_id) if user else None


async def authenticate_device(db: AsyncSession, device_id: str, secret: str) -> Device | None:
    try:
        device = await db.get(Device, uuid.UUID(device_id))
    except ValueError:
        return None
    if device is None or device.removed_at or not hmac.compare_digest(device.secret_hash, sha256(secret)):
        return None
    return device


def _credentials(authorization: str | None, scheme: str) -> str:
    given_scheme, _, value = (authorization or "").partition(" ")
    if given_scheme.lower() != scheme.lower() or not value:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": scheme})
    return value


async def current_login(db: Db, authorization: Annotated[str | None, Header()] = None) -> Login:
    login = await authenticate_access_token(db, _credentials(authorization, "Bearer"))
    if login is None:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return login


async def current_device(db: Db, authorization: Annotated[str | None, Header()] = None) -> Device:
    device_id, _, secret = _credentials(authorization, "Device").partition(":")
    device = await authenticate_device(db, device_id, secret)
    if device is None:
        raise HTTPException(401, "Invalid device credentials", headers={"WWW-Authenticate": "Device"})
    return device


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


CurrentLogin = Annotated[Login, Depends(current_login)]
CurrentDevice = Annotated[Device, Depends(current_device)]
ClientIp = Annotated[str, Depends(client_ip)]
