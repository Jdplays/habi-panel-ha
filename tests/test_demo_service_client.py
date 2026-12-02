"""Tests for the integration's client for the standalone demo services."""

from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from homeassistant.core import HomeAssistant

from custom_components.habi_panel import demo_services


@pytest.fixture(name="service_app")
def service_app_fixture() -> web.Application:
    state: dict[str, Any] = {
        "notifications": [
            {"id": "n1", "title": "Front door", "message": "Motion"},
            {"id": "n2", "title": "", "message": "Cycle complete"},
        ],
        "timers": [
            {"id": "t1", "name": "Tea", "remaining_seconds": 300},
            {"id": "t2", "name": "Bread", "remaining_seconds": 60},
            {"id": "t3", "name": "Expired", "remaining_seconds": 0},
            {"id": "t4", "name": "Soup", "remaining_seconds": 120},
        ],
        "calls": [],
    }

    async def notifications(request: web.Request) -> web.Response:
        return web.json_response({"notifications": state["notifications"]})

    async def timers(request: web.Request) -> web.Response:
        return web.json_response({"timers": state["timers"]})

    async def dismiss(request: web.Request) -> web.Response:
        state["calls"].append(("dismiss", request.match_info["id"]))
        return web.json_response({"dismissed": request.match_info["id"]})

    async def clear_notifications(request: web.Request) -> web.Response:
        state["calls"].append(("clear_notifications", None))
        return web.json_response({"cleared": 2})

    async def start_timer(request: web.Request) -> web.Response:
        state["calls"].append(("start", await request.json()))
        return web.json_response({"timer": {}})

    async def cancel_timer(request: web.Request) -> web.Response:
        state["calls"].append(("cancel", request.match_info["id"]))
        return web.json_response({"cancelled": request.match_info["id"]})

    async def clear_timers(request: web.Request) -> web.Response:
        state["calls"].append(("clear_timers", None))
        return web.json_response({"cleared": 2})

    app = web.Application()
    app["state"] = state
    app.router.add_get("/notifications", notifications)
    app.router.add_delete("/notifications", clear_notifications)
    app.router.add_delete("/notifications/{id}", dismiss)
    app.router.add_get("/timers", timers)
    app.router.add_post("/timers", start_timer)
    app.router.add_delete("/timers", clear_timers)
    app.router.add_delete("/timers/{id}", cancel_timer)
    return app


async def test_fetch_notifications_formats_rows(
    hass: HomeAssistant,
    socket_enabled: None,
    aiohttp_client,
    service_app: web.Application,
) -> None:
    client = await aiohttp_client(service_app)
    url = f"http://{client.server.host}:{client.server.port}"
    result = await demo_services.fetch_notifications(hass, url)
    assert result == [
        {"id": "n1", "title": "Front door", "message": "Motion"},
        {"id": "n2", "title": "", "message": "Cycle complete"},
    ]


async def test_fetch_timers_sorts_by_remaining_and_skips_expired(
    hass: HomeAssistant,
    socket_enabled: None,
    aiohttp_client,
    service_app: web.Application,
) -> None:
    client = await aiohttp_client(service_app)
    url = f"http://{client.server.host}:{client.server.port}"
    result = await demo_services.fetch_timers(hass, url)
    assert result == [
        {"id": "t2", "name": "Bread", "remaining": 60},
        {"id": "t4", "name": "Soup", "remaining": 120},
        {"id": "t1", "name": "Tea", "remaining": 300},
    ]


async def test_actions_reach_the_service(
    hass: HomeAssistant,
    socket_enabled: None,
    aiohttp_client,
    service_app: web.Application,
) -> None:
    client = await aiohttp_client(service_app)
    url = f"http://{client.server.host}:{client.server.port}"
    assert await demo_services.dismiss_notification(hass, url, "n1")
    assert await demo_services.clear_notifications(hass, url)
    assert await demo_services.start_timer(hass, url, name="Tea", seconds=300)
    assert await demo_services.cancel_timer(hass, url, "t1")
    assert await demo_services.clear_timers(hass, url)
    assert service_app["state"]["calls"] == [
        ("dismiss", "n1"),
        ("clear_notifications", None),
        ("start", {"name": "Tea", "duration": 300}),
        ("cancel", "t1"),
        ("clear_timers", None),
    ]


async def test_unreachable_service_returns_none(
    hass: HomeAssistant, socket_enabled: None
) -> None:
    assert await demo_services.fetch_notifications(hass, "http://127.0.0.1:1") is None
    assert await demo_services.fetch_timers(hass, "http://127.0.0.1:1") is None


def test_base_url_defaults_and_trailing_slash() -> None:
    assert demo_services.base_url(None, "http://127.0.0.1:8099") == (
        "http://127.0.0.1:8099"
    )
    assert demo_services.base_url("http://host:1/", "ignored") == "http://host:1"
