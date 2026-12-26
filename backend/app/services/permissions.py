"""What one viewer may do on one device. The database row is the only authority."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthorizedViewer

# name used in the API -> (flag column, timestamp column)
PERMISSIONS = {
    "viewing": ("viewing_permission", "approved_at"),
    "recording": ("recording_permission", "recording_approved_at"),
    "remote_control": ("remote_control_permission", "remote_control_approved_at"),
}


async def viewer_row(
    db: AsyncSession, device_id: uuid.UUID, viewer_user_id: uuid.UUID, lock: bool = False
) -> AuthorizedViewer | None:
    query = select(AuthorizedViewer).where(
        AuthorizedViewer.device_id == device_id, AuthorizedViewer.viewer_user_id == viewer_user_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


def allowed(viewer: AuthorizedViewer | None, permission: str) -> bool:
    """Recording and control also require viewing."""
    if viewer is None or viewer.approval_status != "approved" or not viewer.viewing_permission:
        return False
    return getattr(viewer, PERMISSIONS[permission][0])


def snapshot(viewer: AuthorizedViewer | None) -> dict[str, bool]:
    return {name: allowed(viewer, name) for name in PERMISSIONS}
