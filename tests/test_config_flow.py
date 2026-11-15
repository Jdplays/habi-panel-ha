"""Tests for manual and zeroconf pairing flows."""

from ipaddress import ip_address
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.habi_panel import const

HA_URL = "http://192.168.1.10:8123"


async def _init(hass: HomeAssistant, source: str, data=None) -> dict:
    return await hass.config_entries.flow.async_init(
        const.DOMAIN, context={"source": source}, data=data
    )


def _manual_input(fake_panel) -> dict:
    parts = urlsplit(fake_panel.url)
    return {
        const.CONF_NAME: "Kitchen panel",
        const.CONF_PANEL_URL: f"{parts.hostname}:{parts.port}",
        const.CONF_HA_URL: HA_URL,
    }


async def test_manual_flow_starts_challenge_then_accepts_pin(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    result = await _init(hass, "user", _manual_input(fake_panel))
    assert result["type"] == "form"
    assert result["step_id"] == "pin"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": fake_panel.pin}
    )
    assert result["type"] == "create_entry"
    assert result["data"][const.CONF_DEVICE_ID] == fake_panel.device_id


async def test_invalid_pin_stays_on_pin_step(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    result = await _init(hass, "user", _manual_input(fake_panel))
    fake_panel.confirm_response = (400, {"error": const.PANEL_ERR_INVALID_PIN})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": "000000"}
    )
    assert result["step_id"] == "pin"
    assert result["errors"]["base"] == "invalid_pin"


async def test_zeroconf_discovery_requires_connect_then_pin(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    parts = urlsplit(fake_panel.url)
    info = ZeroconfServiceInfo(
        ip_address=ip_address(parts.hostname),
        ip_addresses=[ip_address(parts.hostname)],
        port=parts.port,
        hostname="habi-panel-test.local.",
        type=const.PANEL_SERVICE_TYPE,
        name="habi-panel-test._habi-panel._tcp.local.",
        properties={"id": fake_panel.device_id, "name": "habi-panel-test"},
    )
    result = await _init(hass, "zeroconf", info)
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {const.CONF_NAME: "Hall", const.CONF_HA_URL: HA_URL}
    )
    assert result["step_id"] == "pin"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": fake_panel.pin}
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "Hall"
