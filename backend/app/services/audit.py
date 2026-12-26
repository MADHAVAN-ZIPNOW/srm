import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


def record(
    db: AsyncSession,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    ip: str | None = None,
    detail: dict | None = None,
) -> None:
    """Adds the entry to the caller's transaction, so it commits together with the change."""
    db.add(AuditLog(action=action, user_id=user_id, device_id=device_id, ip_address=ip, detail=detail))
