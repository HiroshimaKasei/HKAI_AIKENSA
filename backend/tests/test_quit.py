"""The 終了 button: POST /api/system/quit stops the server only from the station PC, never mid-inspection."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from aikensa.core import lifecycle
from aikensa.core.settings import Settings


@pytest.fixture
def local_client(settings: Settings) -> Iterator[TestClient]:
    from aikensa.api.app import create_app

    app = create_app(settings, configure_logging=False)
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c
    lifecycle.set_quit_handler(None)


def test_quit_stops_the_server_once_asked(local_client: TestClient) -> None:
    stopped = threading.Event()
    lifecycle.set_quit_handler(stopped.set)
    assert local_client.get("/api/system/quit").json() == {"available": True, "reason": "ok"}
    assert not lifecycle.quit_requested()

    r = local_client.post("/api/system/quit")
    assert r.status_code == 200
    assert stopped.wait(5) and lifecycle.quit_requested()


def test_quit_needs_a_registered_server(local_client: TestClient) -> None:
    lifecycle.set_quit_handler(None)  # serve --reload / tests: nothing to stop
    assert local_client.get("/api/system/quit").json()["reason"] == "dev"
    assert local_client.post("/api/system/quit").status_code == 501


def test_quit_only_from_the_station_pc(client: TestClient) -> None:
    stopped = threading.Event()
    lifecycle.set_quit_handler(stopped.set)
    try:
        assert client.get("/api/system/quit").json() == {"available": False, "reason": "remote"}
        assert client.post("/api/system/quit").status_code == 403
        assert not stopped.wait(1) and not lifecycle.quit_requested()
    finally:
        lifecycle.set_quit_handler(None)


def test_quit_refused_during_an_inspection(local_client: TestClient) -> None:
    stopped = threading.Event()
    lifecycle.set_quit_handler(stopped.set)
    prod = local_client.app.state.aikensa.runtime.production  # type: ignore[attr-defined]
    prod.state = "busy"
    try:
        assert local_client.post("/api/system/quit").status_code == 409
        assert not lifecycle.quit_requested()
    finally:
        prod.state = "no_part"
