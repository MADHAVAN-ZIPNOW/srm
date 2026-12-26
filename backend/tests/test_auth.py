from conftest import PASSWORD, Account


def test_password_is_never_stored_or_returned(client):
    account = Account(client, "alice")
    me = client.get("/api/v1/auth/me", headers=account.headers).json()
    assert me["email"] == account.email
    assert "password" not in str(me)


def test_wrong_password_and_unknown_email_look_the_same(client):
    account = Account(client, "alice")
    wrong = client.post("/api/v1/auth/login", json={"email": account.email, "password": "x" * 12})
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "x" * 12})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_duplicate_email_and_short_password_are_rejected(client):
    account = Account(client, "alice")
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"username": "someoneelse", "email": account.email.upper(), "password": PASSWORD},
    )
    assert duplicate.status_code == 409
    short = client.post(
        "/api/v1/auth/register", json={"username": "bobby", "email": "b@example.com", "password": "short"}
    )
    assert short.status_code == 422


def test_login_is_rate_limited(client):
    account = Account(client, "alice")
    codes = [
        client.post("/api/v1/auth/login", json={"email": account.email, "password": "x" * 12}).status_code
        for _ in range(6)
    ]
    assert codes[-1] == 429


def test_refresh_rotates_and_reuse_kills_the_login(client):
    account = Account(client, "alice")
    first = client.post("/api/v1/auth/refresh", json={"refresh_token": account.refresh_token})
    assert first.status_code == 200
    rotated = first.json()["refresh_token"]
    assert rotated != account.refresh_token

    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": account.refresh_token})
    assert reuse.status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": rotated}).status_code == 401
    assert client.get("/api/v1/auth/me", headers=account.headers).status_code == 401


def test_logout_invalidates_the_access_token_at_once(client):
    account = Account(client, "alice")
    assert client.post("/api/v1/auth/logout", headers=account.headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=account.headers).status_code == 401


def test_web_login_keeps_the_refresh_token_in_an_httponly_cookie(client):
    account = Account(client, "alice")
    response = client.post("/api/v1/auth/login", json={"email": account.email, "password": PASSWORD})
    assert response.json()["refresh_token"] is None
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie

    foreign = client.post("/api/v1/auth/refresh", json={}, headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert client.post("/api/v1/auth/refresh", json={}).status_code == 200
