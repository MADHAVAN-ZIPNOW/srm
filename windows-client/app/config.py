"""Settings kept on this laptop. No secrets here: those go in Windows Credential Manager."""

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

APP_NAME = "RemoteDesktopClient"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def data_dir() -> Path:
    path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def normalize_server_url(value: str) -> str:
    """HTTPS is required for everything except a server on this same computer."""
    value = value.strip().rstrip("/")
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Enter a server address such as https://example.com")
    if parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS:
        raise ValueError("The server address must start with https://")
    return f"{parts.scheme}://{parts.netloc}"


@dataclass
class Settings:
    server_url: str = ""
    monitor: int = 1
    # Monitors the viewer may switch between. The current one is always included.
    shared_monitors: list[int] = field(default_factory=list)
    frames_per_second: int = 20

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or data_dir() / "settings.json"
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            return cls(**{k: v for k, v in stored.items() if k in cls.__dataclass_fields__})
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, path: Path | None = None) -> None:
        (path or data_dir() / "settings.json").write_text(json.dumps(asdict(self)), encoding="utf-8")
