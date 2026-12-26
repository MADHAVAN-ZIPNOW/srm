import uuid
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import RefreshToken, SharingSession, User, utcnow
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut
from app.security.dependencies import ClientIp, CurrentLogin, Db
from app.security.passwords import hash_password, verify_password
from app.security.rate_limit import check_rate
from app.security.tokens import create_access_token, new_secret, sha256
from app.services import audit, sessions
from app.websocket.hub import hub

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE = "rd_refresh"
COOKIE_PATH = "/api/v1/auth"


@router.post("/register", response_model=UserOut, status_code=201)
async def register(body: RegisterIn, db: Db, ip: ClientIp):
    if not get_settings().allow_registration:
        raise HTTPException(403, "Registration is closed on this server")
    check_rate(f"register:{ip}", 10, 3600)
    check_rate("register-all", 100, 3600)
    email = body.email.lower()
    taken = await db.scalar(
        select(User.id).where(or_(User.email == email, func.lower(User.username) == body.username.lower()))
    )
    if taken:
        raise HTTPException(409, "That email or username is already registered")
    user = User(
        id=uuid.uuid4(), username=body.username, email=email, password_hash=await hash_password(body.password)
    )
    db.add(user)
    try:
        await db.flush()
        audit.record(db, "user.registered", user_id=user.id, ip=ip)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "That email or username is already registered") from None
    return user


def _issue(db: AsyncSession, response: Response, user_id: uuid.UUID, family_id: uuid.UUID, client: str) -> TokenOut:
    settings = get_settings()
    refresh_token = new_secret()
    lifetime = timedelta(days=settings.refresh_token_days)
    db.add(
        RefreshToken(
            user_id=user_id, family_id=family_id, token_hash=sha256(refresh_token), expires_at=utcnow() + lifetime
        )
    )
    if client == "web":
        response.set_cookie(
            COOKIE,
            refresh_token,
            max_age=int(lifetime.total_seconds()),
            path=COOKIE_PATH,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="strict",
        )
    return TokenOut(
        access_token=create_access_token(user_id, family_id),
        expires_in=settings.access_token_minutes * 60,
        refresh_token=refresh_token if client == "desktop" else None,
    )


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, response: Response, db: Db, ip: ClientIp):
    email = body.email.lower()
    check_rate(f"login-ip:{ip}", 30, 60)
    check_rate(f"login:{ip}:{email}", 5, 60)
    # The address can be forged behind some proxies, so also limit per account.
    check_rate(f"login-account:{email}", 20, 900)
    user = await db.scalar(select(User).where(User.email == email))
    if not await verify_password(user.password_hash if user else None, body.password):
        audit.record(db, "auth.login_failed", user_id=user.id if user else None, ip=ip)
        await db.commit()
        raise HTTPException(401, "Incorrect email or password")
    tokens = _issue(db, response, user.id, uuid.uuid4(), body.client)
    audit.record(db, "auth.login", user_id=user.id, ip=ip, detail={"client": body.client})
    await db.commit()
    return tokens


def _presented_token(request: Request, body: RefreshIn) -> tuple[str, str]:
    """Returns (token, client). Cookie requests must come from an allowed origin (CSRF)."""
    if body.refresh_token:
        return body.refresh_token, "desktop"
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "No refresh token")
    origin = request.headers.get("origin")
    if origin and origin not in get_settings().origin_list:
        raise HTTPException(403, "Origin not allowed")
    return token, "web"


async def _revoke_login(db: AsyncSession, user_id: uuid.UUID, family_id: uuid.UUID, reason: str) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    await db.commit()
    await sessions.end_matching(db, reason, SharingSession.viewer_login_id == family_id)
    viewer = hub.get("viewer", user_id)
    if viewer and viewer.family_id == family_id:
        await hub.disconnect("viewer", user_id)


@router.post("/refresh", response_model=TokenOut)
async def refresh(body: RefreshIn, request: Request, response: Response, db: Db, ip: ClientIp):
    check_rate(f"refresh:{ip}", 60, 60)
    token, client = _presented_token(request, body)
    row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == sha256(token)).with_for_update())
    if row is None or row.revoked_at or row.expires_at <= utcnow():
        raise HTTPException(401, "Invalid refresh token")
    if row.used_at:
        # A rotated token came back: assume it was stolen and end the whole login.
        audit.record(db, "auth.refresh_reuse", user_id=row.user_id, ip=ip)
        await _revoke_login(db, row.user_id, row.family_id, "token_reuse")
        raise HTTPException(401, "Invalid refresh token")
    row.used_at = utcnow()
    tokens = _issue(db, response, row.user_id, row.family_id, client)
    await db.commit()
    return tokens


@router.post("/logout", status_code=204)
async def logout(login: CurrentLogin, response: Response, db: Db, ip: ClientIp):
    audit.record(db, "auth.logout", user_id=login.user.id, ip=ip)
    await _revoke_login(db, login.user.id, login.family_id, "viewer_logged_out")
    response.delete_cookie(COOKIE, path=COOKIE_PATH)


@router.get("/me", response_model=UserOut)
async def me(login: CurrentLogin):
    return login.user
