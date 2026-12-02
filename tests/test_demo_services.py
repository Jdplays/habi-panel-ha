"""Tests for the standalone demo notification/time HTTP services.

The services live outside the integration by design, so these tests load
their ``server.py`` modules by path and exercise the real HTTP surface on
a loopback socket.
"""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ROOT / "demo_services"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="notification_service")
def notification_service_fixture(
    socket_enabled: None,
) -> Iterator[tuple[ModuleType, str]]:
    module = _load(
        "demo_notification_service",
        SERVICES / "notification-service" / "server.py",
    )
    server = module.build_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield module, f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture(name="time_service")
def time_service_fixture(socket_enabled: None) -> Iterator[tuple[ModuleType, str]]:
    module = _load("demo_time_service", SERVICES / "time-service" / "server.py")
    server = module.build_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield module, f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _call(
    url: str,
    method: str = "GET",
    payload: dict | None = None,
) -> tuple[int, dict]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_notification_service_post_list_and_dismiss(notification_service) -> None:
    _module, base = notification_service
    status, created = _call(
        f"{base}/notifications",
        "POST",
        {"title": "Front door", "message": "Motion detected"},
    )
    assert status == 201
    notification = created["notification"]
    assert notification["title"] == "Front door"
    assert notification["message"] == "Motion detected"

    status, listed = _call(f"{base}/notifications")
    assert status == 200
    assert [item["id"] for item in listed["notifications"]] == [notification["id"]]

    status, dismissed = _call(f"{base}/notifications/{notification['id']}", "DELETE")
    assert status == 200
    assert dismissed["dismissed"] == notification["id"]

    _, listed = _call(f"{base}/notifications")
    assert listed["notifications"] == []


def test_notification_service_rejects_missing_message(notification_service) -> None:
    _module, base = notification_service
    status, body = _call(f"{base}/notifications", "POST", {"title": "No body"})
    assert status == 400
    assert "message" in body["error"]


def test_time_service_add_list_and_cancel(time_service) -> None:
    _module, base = time_service
    status, created = _call(f"{base}/timers", "POST", {"name": "Tea", "duration": "5m"})
    assert status == 201
    timer = created["timer"]
    assert timer["name"] == "Tea"
    assert timer["duration_seconds"] == 300
    assert 295 <= timer["remaining_seconds"] <= 300

    status, listed = _call(f"{base}/timers")
    assert status == 200
    assert [item["id"] for item in listed["timers"]] == [timer["id"]]
    assert 0 < listed["timers"][0]["remaining_seconds"] <= 300

    status, cancelled = _call(f"{base}/timers/{timer['id']}", "DELETE")
    assert status == 200
    assert cancelled["cancelled"] == timer["id"]

    _, listed = _call(f"{base}/timers")
    assert listed["timers"] == []


def test_time_service_parses_compact_durations(time_service) -> None:
    module, _base = time_service
    assert module.parse_duration("90s") == 90
    assert module.parse_duration("5m") == 300
    assert module.parse_duration("1h30m") == 5400
    assert module.parse_duration(30) == 30
    assert module.parse_duration("0s") is None
    assert module.parse_duration("later") is None
