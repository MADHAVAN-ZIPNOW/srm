import hashlib
import secrets
import uuid
from datetime import timedelta

import jwt

from app.config import get_settings
from app.models import utcnow

# No 0/O or 1/I, so a code can be read out over the phone.
PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def sha256(value: str) -> str:
    """For high-entropy random secrets only. Passwords use Argon2."""
    return hashlib.sha256(value.encode()).hexdigest()


def new_pairing_code() -> str:
    return "".join(secrets.choice(PAIRING_ALPHABET) for _ in range(8))


def create_access_token(user_id: uuid.UUID, family_id: uuid.UUID) -> str:
    settings = get_settings()
    now = utcnow()
    claims = {
        "sub": str(user_id),
        "sid": str(family_id),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "sid", "type"]},
        )
        if claims["type"] != "access":
            return None
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError):
        return None
