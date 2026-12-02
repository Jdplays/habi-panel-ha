"""Panel WebSocket actions for the demo notification/time services."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import const, demo_services


async def _connect(hass, connect_panel, token, device_id):
    conn = await connect_panel(hass.http.app, token)
    resp = await conn.send(const.TYPE_HELLO, device=device_id)
    assert resp is not None and resp["success"] is True
    return conn


async def test_notification_action_reaches_service(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    monkeypatch,
) -> None:
    calls: list[tuple[str, str]] = []

    async def fake_dismiss(_hass, url, notification_id):
        calls.append((url, notification_id))
        return True

    async def fake_fetch(_hass, _url):
        return []

    monkeypatch.setattr(demo_services, "dismiss_notification", fake_dismiss)
    monkeypatch.setattr(demo_services, "fetch_notifications", fake_fetch)
    monkeypatch.setattr(demo_services, "fetch_timers", fake_fetch)
    hass.config_entries.async_update_entry(
        paired_panel,
        options={const.CONF_NOTIFICATION_URL: "http://demo:8099/"},
    )

    conn = await _connect(
        hass, connect_panel, panel_identity.access_token, panel_identity.device_id
    )
    resp = await conn.send(
        const.TYPE_NOTIFICATION_ACTION, action="dismiss", notification_id="n1"
    )
    assert resp is not None and resp["success"] is True
    await hass.async_block_till_done()
    assert calls == [("http://demo:8099", "n1")]
    await conn.close()


async def test_timer_action_reaches_service(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    monkeypatch,
) -> None:
    calls: list[tuple[str, str, int]] = []

    async def fake_start(_hass, url, *, name, seconds):
        calls.append((url, name, seconds))
        return True

    async def fake_fetch(_hass, _url):
        return []

    monkeypatch.setattr(demo_services, "start_timer", fake_start)
    monkeypatch.setattr(demo_services, "fetch_notifications", fake_fetch)
    monkeypatch.setattr(demo_services, "fetch_timers", fake_fetch)
    hass.config_entries.async_update_entry(
        paired_panel,
        options={const.CONF_TIME_URL: "http://clock:8100"},
    )

    conn = await _connect(
        hass, connect_panel, panel_identity.access_token, panel_identity.device_id
    )
    resp = await conn.send(
        const.TYPE_TIMER_ACTION, action="start", name="Tea", seconds=300
    )
    assert resp is not None and resp["success"] is True
    await hass.async_block_till_done()
    assert calls == [("http://clock:8100", "Tea", 300)]
    await conn.close()


async def test_notification_action_requires_hello(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    resp = await conn.send(
        const.TYPE_NOTIFICATION_ACTION, action="dismiss", notification_id="n1"
    )
    assert resp is not None and resp["success"] is False
    assert resp["error"]["code"] == const.ERR_PROTOCOL_ORDER
    await conn.close()
