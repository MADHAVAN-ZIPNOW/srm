from conftest import PASSWORD

from app.config import get_settings


def test_security_headers_are_set(client):
    response = client.get("/api/v1/auth/me")
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"


def test_registration_can_be_closed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_registration", False)
    body = {"username": "latecomer", "email": "late@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=body).status_code == 403


def test_login_is_limited_per_account_whatever_the_address(client):
    body = {"email": "target@example.com", "password": "x" * 12}
    from app.security import rate_limit

    codes = []
    for _ in range(21):
        for key in [k for k in rate_limit._hits if not k.startswith("login-account:")]:
            del rate_limit._hits[key]  # as if every attempt came from a new address
        codes.append(client.post("/api/v1/auth/login", json=body).status_code)
    assert codes == [401] * 20 + [429]


def test_a_device_can_remove_itself(pair):
    assert pair.client.delete("/api/v1/device", headers=pair.device_headers).status_code == 204
    assert pair.client.post("/api/v1/device/pairing-codes", headers=pair.device_headers).status_code == 401
    assert pair.client.get("/api/v1/devices", headers=pair.friend.headers).json() == []
