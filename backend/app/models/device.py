import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, utcnow


class Device(IdMixin, Base):
    __tablename__ = "devices"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device_name: Mapped[str] = mapped_column(String(100))
    operating_system: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="offline")
    secret_hash: Mapped[str] = mapped_column(String(64))
    last_seen: Mapped[datetime | None]
    removed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class PairingCode(IdMixin, Base):
    __tablename__ = "pairing_codes"

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class AuthorizedViewer(IdMixin, Base):
    __tablename__ = "authorized_viewers"
    __table_args__ = (UniqueConstraint("device_id", "viewer_user_id", name="uq_viewer_per_device"),)

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    viewer_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # pending | approved | rejected | revoked
    approval_status: Mapped[str] = mapped_column(String(10), default="pending")
    # Three separate grants, each switched on only from the device itself.
    viewing_permission: Mapped[bool] = mapped_column(default=False)
    recording_permission: Mapped[bool] = mapped_column(default=False)
    remote_control_permission: Mapped[bool] = mapped_column(default=False)
    approved_at: Mapped[datetime | None]  # when viewing was granted
    recording_approved_at: Mapped[datetime | None]
    remote_control_approved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
