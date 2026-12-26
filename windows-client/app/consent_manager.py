"""What this laptop currently allows. This is the last line of defence.

Mouse and keyboard commands come straight from the viewer, without passing the server,
so every one of them is checked here.
"""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

NO_PERMISSIONS = {"viewing": False, "recording": False, "remote_control": False}
# An Allow must be used at once; it cannot be saved up and used later.
CONSENT_SECONDS = 60
# Remote input pauses this long after the person here moves their own mouse.
LOCAL_PRIORITY_SECONDS = 2.0


class LocalGrants:
    """What the person at this laptop ticked, remembered here.

    The server cannot add to it, so a faulty or compromised server cannot hand out control."""

    def __init__(self, path: Path):
        self.path = path

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, email: str) -> set[str]:
        return set(self._load().get(email.lower(), [])) & set(NO_PERMISSIONS)

    def set(self, email: str, permission: str, granted: bool) -> None:
        current = self.get(email)
        current = current | {permission} if granted else current - {permission}
        if permission == "viewing" and not granted:
            current = set()
        data = self._load()
        data[email.lower()] = sorted(current)
        self.path.write_text(json.dumps(data), encoding="utf-8")


@dataclass
class SessionGate:
    # Sessions just allowed here and not yet started: id -> when.
    consented: dict[str, float] = field(default_factory=dict)
    session_id: str | None = None
    # The most this viewer may have, according to the ticks made on this laptop.
    ceiling: set[str] = field(default_factory=set)
    viewer_email: str = ""
    local_activity_at: float = float("-inf")
    viewer_name: str = ""
    permissions: dict[str, bool] = field(default_factory=lambda: dict(NO_PERMISSIONS))
    control_enabled: bool = False
    recording: bool = False
    server_connected: bool = False
    last_input_at: float = float("-inf")

    def allow(self, session_id: str, viewer_name: str, viewer_email: str, ceiling: set[str]) -> None:
        self.consented[session_id] = time.monotonic()
        self.viewer_name = viewer_name
        self.viewer_email = viewer_email
        self.ceiling = set(ceiling)

    def start(self, session_id: str, permissions: dict) -> bool:
        """False, and nothing happens, unless the person here allowed this session."""
        if not isinstance(session_id, str) or not session_id:
            return False
        if session_id != self.session_id:
            allowed_at = self.consented.get(session_id)
            if allowed_at is None or time.monotonic() - allowed_at > CONSENT_SECONDS:
                return False
        if permissions.get("viewing") is not True or "viewing" not in self.ceiling:
            return False
        self.consented.pop(session_id, None)
        if session_id != self.session_id:
            self.control_enabled = self.recording = False
        self.session_id = session_id
        self.set_permissions(permissions)
        return True

    def set_permissions(self, permissions: dict) -> None:
        self.permissions = {
            name: permissions.get(name) is True and name in self.ceiling for name in NO_PERMISSIONS
        }
        if not self.permissions["remote_control"]:
            self.control_enabled = False
        # The recording indicator is left alone: if a recording is reported, keep showing it.

    def set_control(self, enabled: bool) -> None:
        self.control_enabled = enabled and self.permissions["remote_control"]

    def may_inject(self) -> bool:
        return (
            self.session_id is not None
            and self.server_connected
            and self.permissions["remote_control"]
            and self.control_enabled
            and time.monotonic() - self.local_activity_at >= LOCAL_PRIORITY_SECONDS
        )

    def local_activity(self) -> None:
        self.local_activity_at = time.monotonic()

    def lost_server(self) -> None:
        # Revocations cannot reach us, so stop obeying input at once.
        self.server_connected = False
        self.control_enabled = False
        self.recording = False

    def end(self) -> None:
        self.consented.clear()
        self.ceiling = set()
        self.session_id = None
        self.viewer_name = self.viewer_email = ""
        self.permissions = dict(NO_PERMISSIONS)
        self.control_enabled = self.recording = False

    def note_input(self) -> None:
        self.last_input_at = time.monotonic()

    def remote_input_recently(self, seconds: float = 3.0) -> bool:
        """Used to stop a remote controller from clicking their own permissions on."""
        return self.control_enabled or time.monotonic() - self.last_input_at < seconds
