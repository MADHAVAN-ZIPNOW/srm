"""This laptop's identity and its Windows integration."""

import platform
import sys
import winreg

import keyring
from keyring.errors import PasswordDeleteError

from app.config import APP_NAME

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def operating_system() -> str:
    build = int(platform.version().split(".")[-1])
    release = "11" if build >= 22000 else platform.release()
    return f"Windows {release} (build {build})"


def device_name() -> str:
    return platform.node()[:100] or "Windows laptop"


def load_credentials(server_url: str) -> tuple[str, str] | None:
    """Stored in Windows Credential Manager, separately for each server."""
    stored = keyring.get_password(APP_NAME, server_url)
    if not stored or ":" not in stored:
        return None
    device_id, secret = stored.split(":", 1)
    return device_id, secret


def save_credentials(server_url: str, device_id: str, secret: str) -> None:
    keyring.set_password(APP_NAME, server_url, f"{device_id}:{secret}")


def delete_credentials(server_url: str) -> None:
    try:
        keyring.delete_password(APP_NAME, server_url)
    except PasswordDeleteError:
        pass


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    return f'"{sys.executable.replace("python.exe", "pythonw.exe")}" -m app.main --minimized'


def starts_with_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
        return True
    except OSError:
        return False


def set_start_with_windows(enabled: bool) -> None:
    """Only ever called from the checkbox the person at this laptop ticks."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except OSError:
                pass
