from conftest import read_until


def control(session_id, enabled=True):
    return {"type": "control", "session_id": session_id, "enabled": enabled}


def record(session_id, action="start-recording"):
    return {"type": action, "session_id": session_id}


def recordings(pair, account=None):
    return pair.client.get("/api/v1/recordings", headers=(account or pair.viewer).headers).json()


def test_viewing_alone_allows_neither_control_nor_recording(pair):
    pair.authorize()
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        for message in (control(session_id), record(session_id)):
            viewer.send_json(message)
            assert viewer.receive_json()["type"] == "error"
        assert recordings(pair) == []


def test_session_start_tells_both_sides_the_permissions(pair):
    pair.authorize("remote_control")
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        pair.request_session()
        session_id = device.receive_json()["session_id"]
        device.send_json({"type": "consent-response", "session_id": session_id, "allow": True})
        expected = {"viewing": True, "recording": False, "remote_control": True}
        assert viewer.receive_json()["permissions"] == expected
        assert device.receive_json()["permissions"] == expected


def test_control_is_announced_and_stops_when_revoked(pair):
    viewer_id = pair.authorize("remote_control")
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        viewer.send_json(control(session_id))
        assert device.receive_json() == control(session_id)
        assert viewer.receive_json() == control(session_id)

        pair.permission("DELETE", viewer_id, "remote_control")
        assert read_until(device, "permissions-changed")["permissions"]["remote_control"] is False
        read_until(viewer, "permissions-changed")
        viewer.send_json(control(session_id))
        assert viewer.receive_json()["type"] == "error"


def test_record_stop_and_save(pair):
    pair.authorize("recording")
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        viewer.send_json(record(session_id))
        recording_id = viewer.receive_json()["recording_id"]
        assert device.receive_json()["type"] == "recording-started"  # drives the indicator
        viewer.send_json(record(session_id))
        assert viewer.receive_json()["detail"] == "A recording is already running"

        url = f"/api/v1/recordings/{recording_id}/file"
        saved = {"file_name": "session.mp4", "file_size": 1234}
        assert pair.client.put(url, json=saved, headers=pair.viewer.headers).status_code == 409

        viewer.send_json(record(session_id, "stop-recording"))
        assert viewer.receive_json()["type"] == "recording-stopped"
        assert device.receive_json()["type"] == "recording-stopped"

        assert pair.client.put(url, json=saved, headers=pair.friend.headers).status_code == 404
        assert pair.client.put(url, json=saved, headers=pair.viewer.headers).status_code == 200
        # The device owner can see that the recording happened.
        row = recordings(pair, pair.friend)[0]
        assert (row["recording_status"], row["file_size"]) == ("stopped", 1234)


def test_the_friend_can_stop_a_recording(pair):
    pair.authorize("recording")
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        device.send_json(record(session_id))
        assert device.receive_json()["type"] == "error"  # only the viewer starts
        viewer.send_json(record(session_id))
        device.receive_json()
        device.send_json(record(session_id, "stop-recording"))
        assert read_until(viewer, "recording-stopped")["reason"] == "stopped_by_device"


def test_revoking_recording_stops_it_but_not_the_session(pair):
    viewer_id = pair.authorize("recording")
    with pair.viewer_socket() as viewer, pair.device_socket() as device:
        session_id = pair.start_session(device, viewer)
        viewer.send_json(record(session_id))
        device.receive_json()
        pair.permission("DELETE", viewer_id, "recording")
        assert read_until(device, "recording-stopped")["reason"] == "permission_revoked"
        assert recordings(pair)[0]["recording_status"] == "interrupted"
        history = pair.client.get("/api/v1/sessions", headers=pair.viewer.headers).json()
        assert history[0]["session_status"] == "active"


def test_recording_stops_with_the_session_or_a_dropped_connection(pair):
    pair.authorize("recording")
    with pair.viewer_socket() as viewer:
        with pair.device_socket() as device:
            session_id = pair.start_session(device, viewer)
            viewer.send_json(record(session_id))
            device.receive_json()
        assert read_until(viewer, "recording-stopped")["reason"] == "device_disconnected"
        with pair.device_socket() as device:
            read_until(device, "session-resumed")
            viewer.send_json(record(session_id))
            read_until(device, "recording-started")
            device.send_json({"type": "stop-session", "session_id": session_id})
            assert read_until(device, "recording-stopped")["reason"] == "stopped_by_device"
    assert [r["recording_status"] for r in recordings(pair)] == ["interrupted", "interrupted"]
