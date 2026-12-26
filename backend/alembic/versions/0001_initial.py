"""initial schema"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _time(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _fk(name: str, target: str, ondelete: str = "CASCADE", nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _text(name: str, length: int, nullable: bool = False, **kwargs) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=nullable, **kwargs)


def upgrade() -> None:
    op.create_table(
        "users",
        _id(),
        _text("username", 50, unique=True),
        _text("email", 254, unique=True),
        _text("password_hash", 255),
        _time("created_at"),
    )
    op.create_table(
        "refresh_tokens",
        _id(),
        _fk("user_id", "users.id"),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        _text("token_hash", 64, unique=True),
        _time("expires_at"),
        _time("used_at", True),
        _time("revoked_at", True),
        _time("created_at"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])
    op.create_table(
        "devices",
        _id(),
        _fk("user_id", "users.id"),
        _text("device_name", 100),
        _text("operating_system", 100),
        _text("status", 10),
        _text("secret_hash", 64),
        _time("last_seen", True),
        _time("removed_at", True),
        _time("created_at"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.create_table(
        "pairing_codes",
        _id(),
        _fk("device_id", "devices.id"),
        _text("code_hash", 64),
        _time("expires_at"),
        _time("used_at", True),
    )
    op.create_index("ix_pairing_codes_device_id", "pairing_codes", ["device_id"])
    op.create_index("ix_pairing_codes_code_hash", "pairing_codes", ["code_hash"])
    op.create_table(
        "authorized_viewers",
        _id(),
        _fk("device_id", "devices.id"),
        _fk("viewer_user_id", "users.id"),
        _text("approval_status", 10),
        sa.Column("viewing_permission", sa.Boolean(), nullable=False),
        sa.Column("recording_permission", sa.Boolean(), nullable=False),
        sa.Column("remote_control_permission", sa.Boolean(), nullable=False),
        _time("approved_at", True),
        _time("recording_approved_at", True),
        _time("remote_control_approved_at", True),
        _time("created_at"),
        sa.UniqueConstraint("device_id", "viewer_user_id", name="uq_viewer_per_device"),
    )
    op.create_index("ix_authorized_viewers_viewer_user_id", "authorized_viewers", ["viewer_user_id"])
    op.create_table(
        "sharing_sessions",
        _id(),
        _fk("device_id", "devices.id"),
        _fk("viewer_user_id", "users.id"),
        sa.Column("viewer_login_id", sa.Uuid(), nullable=False),
        _text("session_status", 20),
        _time("consent_timestamp", True),
        _time("started_at", True),
        _time("ended_at", True),
        _text("end_reason", 40, True),
        _time("expires_at"),
        _time("created_at"),
    )
    op.create_index("ix_sharing_sessions_viewer_user_id", "sharing_sessions", ["viewer_user_id"])
    op.create_index(
        "uq_one_open_session_per_device",
        "sharing_sessions",
        ["device_id"],
        unique=True,
        postgresql_where=sa.text("session_status IN ('pending_consent', 'active')"),
    )
    op.create_table(
        "recording_sessions",
        _id(),
        _fk("sharing_session_id", "sharing_sessions.id"),
        _text("recording_status", 12),
        _text("stop_reason", 40, True),
        _time("started_at"),
        _time("ended_at", True),
        _text("file_path", 255, True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_recording_sessions_sharing_session_id", "recording_sessions", ["sharing_session_id"])
    op.create_index(
        "uq_one_recording_per_session",
        "recording_sessions",
        ["sharing_session_id"],
        unique=True,
        postgresql_where=sa.text("recording_status = 'recording'"),
    )
    op.create_table(
        "audit_logs",
        _id(),
        _fk("user_id", "users.id", "SET NULL", True),
        _fk("device_id", "devices.id", "SET NULL", True),
        _text("action", 50),
        sa.Column("detail", sa.JSON(), nullable=True),
        _text("ip_address", 45, True),
        _time("timestamp"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_device_id", "audit_logs", ["device_id"])
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])


def downgrade() -> None:
    for table in (
        "audit_logs",
        "recording_sessions",
        "sharing_sessions",
        "authorized_viewers",
        "pairing_codes",
        "devices",
        "refresh_tokens",
        "users",
    ):
        op.drop_table(table)
