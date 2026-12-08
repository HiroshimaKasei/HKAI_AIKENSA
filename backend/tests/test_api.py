from __future__ import annotations

import time

from fastapi.testclient import TestClient


def _wait_for_frame(client: TestClient, cam: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if client.get(f"/api/cameras/{cam}/snapshot.jpg").status_code == 200:
            return
        time.sleep(0.05)
    raise AssertionError(f"no frame from {cam}")


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["station"] == "test"


def test_status_and_station(client: TestClient) -> None:
    st = client.get("/api/status").json()
    assert st["running"] is True
    assert {c["camera_id"] for c in st["cameras"]} == {"cam1", "cam2"}
    assert client.get("/api/station").json()["name"] == "テスト"


def test_snapshot_is_jpeg(client: TestClient) -> None:
    _wait_for_frame(client, "cam2")
    r = client.get("/api/cameras/cam2/snapshot.jpg?max_width=160")
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"


def test_unknown_camera_404(client: TestClient) -> None:
    assert client.get("/api/cameras/nope/snapshot.jpg").status_code == 404


def test_preview_websocket_streams_jpeg(client: TestClient) -> None:
    with client.websocket_connect("/ws/cameras/cam2/preview?fps=20&max_width=160") as ws:
        data = ws.receive_bytes()
        assert data[:2] == b"\xff\xd8"


def test_sim_button_press_emits_trigger_event(client: TestClient) -> None:
    with client.websocket_connect("/ws/events") as ws:
        assert ws.receive_json()["type"] == "hello"
        r = client.post("/api/io/sim/inputs/0", json={"pulse_ms": 100})
        assert r.status_code == 204
        for _ in range(50):
            ev = ws.receive_json()
            if ev["type"] == "inspection.trigger":
                assert ev["data"]["source"] == "io"
                break
        else:
            raise AssertionError("no trigger event")


def test_manual_trigger(client: TestClient) -> None:
    assert client.post("/api/trigger").json()["count"] == 1


def test_sim_input_validation(client: TestClient) -> None:
    assert client.post("/api/io/sim/inputs/99", json={"value": True}).status_code == 422
    assert client.post("/api/io/sim/inputs/0", json={}).status_code == 422
