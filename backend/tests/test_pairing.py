from conftest import Account


def test_pairing_needs_a_code_and_the_friends_approval(pair):
    with pair.viewer_socket(), pair.device_socket() as device:
        assert pair.claim(pair.pairing_code()).json()["approval_status"] == "pending"
        assert device.receive_json()["type"] == "viewer-request"
        # A code alone gives no access.
        assert pair.request_session().status_code == 404


def test_code_works_once_and_a_new_code_cancels_the_old_one(pair):
    old = pair.pairing_code()
    new = pair.pairing_code()
    assert pair.claim(old).status_code == 404
    assert pair.claim(new.lower()).status_code == 200
    assert pair.claim(new, Account(pair.client, "stranger")).status_code == 404


def test_code_guessing_is_rate_limited(pair):
    codes = [pair.claim("AAAA-AAAA").status_code for _ in range(6)]
    assert codes == [404] * 5 + [429]


def test_viewer_cannot_grant_themselves_anything(pair):
    viewer_id = pair.request_access()
    # A signed-in user token is not a device credential, not even the owner's.
    for account in (pair.viewer, pair.friend):
        for name in ("viewing", "recording", "remote_control"):
            url = f"/api/v1/device/viewers/{viewer_id}/permissions/{name}"
            assert pair.client.put(url, headers=account.headers).status_code == 401


def test_each_permission_is_granted_and_revoked_separately(pair):
    viewer_id = pair.request_access()
    assert pair.permission("PUT", viewer_id, "remote_control").status_code == 409  # viewing comes first

    def state():
        row = pair.client.get("/api/v1/device/viewers", headers=pair.device_headers).json()[0]
        flags = (row["viewing_permission"], row["recording_permission"], row["remote_control_permission"])
        stamps = (row["approved_at"], row["recording_approved_at"], row["remote_control_approved_at"])
        assert [bool(s) for s in stamps] == list(flags)
        return flags

    assert state() == (False, False, False)
    pair.permission("PUT", viewer_id, "viewing")
    assert state() == (True, False, False)
    pair.permission("PUT", viewer_id, "recording")
    pair.permission("PUT", viewer_id, "remote_control")
    pair.permission("DELETE", viewer_id, "recording")
    assert state() == (True, False, True)
    pair.permission("DELETE", viewer_id, "viewing")  # takes everything with it
    assert state() == (False, False, False)
    assert pair.permission("PUT", viewer_id, "viewing").status_code == 409  # must pair again


def test_device_list_shows_only_what_the_caller_may_see(pair):
    pair.authorize()
    owner_view = pair.client.get("/api/v1/devices", headers=pair.friend.headers).json()
    assert owner_view[0]["is_owner"] and len(owner_view[0]["authorized_viewers"]) == 1

    viewer_view = pair.client.get("/api/v1/devices", headers=pair.viewer.headers).json()
    assert viewer_view[0]["my_access"] == "approved" and viewer_view[0]["authorized_viewers"] == []

    stranger = Account(pair.client, "stranger")
    assert pair.client.get("/api/v1/devices", headers=stranger.headers).json() == []
    assert pair.client.delete(f"/api/v1/devices/{pair.device_id}", headers=stranger.headers).status_code == 404


def test_wrong_device_secret_is_refused(pair):
    headers = {"Authorization": f"Device {pair.device_id}:wrong"}
    assert pair.client.post("/api/v1/device/pairing-codes", headers=headers).status_code == 401
