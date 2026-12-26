import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, utcnow

OPEN_STATUSES = ("pending_consent", "active")


class SharingSession(IdMixin, Base):
    __tablename__ = "sharing_sessions"
    __table_args__ = (
        # The database itself guarantees at most one open session per device.
        Index(
            "uq_one_open_session_per_device",
            "device_id",
            unique=True,
            postgresql_where=text("session_status IN ('pending_consent', 'active')"),
        ),
    )

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    viewer_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # The login that asked. The friend's Allow applies to it and to no other.
    viewer_login_id: Mapped[uuid.UUID]
    # pending_consent | active | rejected | expired | ended
    session_status: Mapped[str] = mapped_column(String(20), default="pending_consent")
    consent_timestamp: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    end_reason: Mapped[str | None] = mapped_column(String(40))
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class RecordingSession(IdMixin, Base):
    """Metadata only. The video is recorded and kept on the viewer's computer."""

    __tablename__ = "recording_sessions"
    __table_args__ = (
        Index(
            "uq_one_recording_per_session",
            "sharing_session_id",
            unique=True,
            postgresql_where=text("recording_status = 'recording'"),
        ),
    )

    sharing_session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sharing_sessions.id", ondelete="CASCADE"), index=True
    )
    # recording | stopped (ended by a person) | interrupted (ended by the system)
    recording_status: Mapped[str] = mapped_column(String(12), default="recording")
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    ended_at: Mapped[datetime | None]
    file_path: Mapped[str | None] = mapped_column(String(255))  # file name on the viewer's computer
    file_size: Mapped[int | None] = mapped_column(BigInteger)


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_logs"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(50))
    detail: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    timestamp: Mapped[datetime] = mapped_column(default=utcnow, index=True)
