"""STUN/TURN settings handed to the two peers of a consented session."""

import base64
import hashlib
import hmac
import time

from app.config import get_settings, split_csv


def ice_servers(label: str) -> list[dict]:
    settings = get_settings()
    servers: list[dict] = []
    if stun := split_csv(settings.stun_urls):
        servers.append({"urls": stun})
    turn = split_csv(settings.turn_urls)
    if turn and settings.turn_shared_secret:
        # coturn "use-auth-secret": short-lived credentials, so no TURN password is ever shipped.
        expires = int(time.time()) + settings.session_max_minutes * 60
        username = f"{expires}:{label}"
        digest = hmac.new(settings.turn_shared_secret.encode(), username.encode(), hashlib.sha1).digest()
        servers.append({"urls": turn, "username": username, "credential": base64.b64encode(digest).decode()})
    return servers
