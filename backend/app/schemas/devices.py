import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DeviceIn(BaseModel):
    device_name: str = Field(min_length=1, max_length=100)
    operating_system: str = Field(min_length=1, max_length=100)


class ViewerOut(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    approval_status: str
    viewing_permission: bool
    recording_permission: bool
    remote_control_permission: bool
    approved_at: datetime | None
    recording_approved_at: datetime | None
    remote_control_approved_at: datetime | None


class RecordingFileIn(BaseModel):
    # A bare file name: no folders, so nothing about the viewer's disk layout is stored.
    file_name: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\]+$")
    file_size: int = Field(ge=0)


class RecordingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sharing_session_id: uuid.UUID
    recording_status: str
    stop_reason: str | None
    started_at: datetime
    ended_at: datetime | None
    file_path: str | None
    file_size: int | None


class DeviceOut(BaseModel):
    id: uuid.UUID
    device_name: str
    operating_system: str
    status: str
    last_seen: datetime | None
    created_at: datetime
    is_owner: bool
    # pending or approved, for devices shared with me
    my_access: str | None = None
    my_permissions: dict[str, bool] | None = None
    # filled only for the owner
    authorized_viewers: list[ViewerOut] = []


class DeviceRegisteredOut(BaseModel):
    id: uuid.UUID
    device_secret: str  # shown once; only its hash is stored


class PairingCodeOut(BaseModel):
    code: str
    expires_at: datetime


class PairingClaimIn(BaseModel):
    code: str = Field(min_length=8, max_length=20)


class PairingClaimOut(BaseModel):
    device_id: uuid.UUID
    device_name: str
    approval_status: str


class SessionIn(BaseModel):
    device_id: uuid.UUID


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: uuid.UUID
    viewer_user_id: uuid.UUID
    session_status: str
    consent_timestamp: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    end_reason: str | None
    expires_at: datetime
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None
    device_id: uuid.UUID | None
    action: str
    detail: dict | None
    timestamp: datetime
