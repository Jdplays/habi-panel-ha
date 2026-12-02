"""Tests for manual and zeroconf pairing flows."""

from ipaddress import ip_address
from urllib.parse import urlsplit

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.habi_panel import const
from custom_components.habi_panel.config_flow import _normalise_url

HA_URL = "http://192.168.1.10:8123"
DEAD_URL = "127.0.0.1:1"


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


def _zeroconf_info(fake_panel) -> ZeroconfServiceInfo:
    parts = urlsplit(fake_panel.url)
    return ZeroconfServiceInfo(
        ip_address=ip_address(parts.hostname),
        ip_addresses=[ip_address(parts.hostname)],
        port=parts.port,
        hostname="habi-panel-test.local.",
        type=const.PANEL_SERVICE_TYPE,
        name="habi-panel-test._habi-panel._tcp.local.",
        properties={"id": fake_panel.device_id, "name": "habi-panel-test"},
    )


async def _pair(hass: HomeAssistant, fake_panel) -> dict:
    """Run the manual flow through to a created entry."""
    result = await _init(hass, "user", _manual_input(fake_panel))
    assert result["step_id"] == "pin"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": fake_panel.pin}
    )


async def test_manual_flow_starts_challenge_then_accepts_pin(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    result = await _pair(hass, fake_panel)
    assert result["type"] == "create_entry"
    assert result["data"][const.CONF_DEVICE_ID] == fake_panel.device_id
    assert result["data"][const.CONF_CAPABILITIES] == {"relays": 2}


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
    # The challenge is still alive: no second /pair/start.
    starts = [
        call for call in fake_panel.calls if call.path == const.PAIR_START_ENDPOINT
    ]
    assert len(starts) == 1


@pytest.mark.parametrize(
    "error", [const.PANEL_ERR_CHALLENGE_EXPIRED, const.PANEL_ERR_TOO_MANY_ATTEMPTS]
)
async def test_dead_challenge_gets_a_fresh_pin(
    hass: HomeAssistant, fake_panel, socket_enabled: None, error: str
) -> None:
    """Expired/locked challenges cannot be retried; the panel gets a new PIN."""
    result = await _init(hass, "user", _manual_input(fake_panel))
    fake_panel.confirm_response = (400, {"error": error})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": "000000"}
    )
    assert result["step_id"] == "pin"
    assert result["errors"]["base"] == error
    starts = [
        call for call in fake_panel.calls if call.path == const.PAIR_START_ENDPOINT
    ]
    assert len(starts) == 2

    # The fresh challenge accepts the panel's PIN.
    fake_panel.confirm_response = (
        200,
        {"device_id": fake_panel.device_id, "name": "habi-panel-test"},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pin": fake_panel.pin}
    )
    assert result["type"] == "create_entry"


async def test_panel_unreachable_stays_on_user_step(
    hass: HomeAssistant, socket_enabled: None
) -> None:
    result = await _init(
        hass,
        "user",
        {
            const.CONF_NAME: "Kitchen panel",
            const.CONF_PANEL_URL: DEAD_URL,
            const.CONF_HA_URL: HA_URL,
        },
    )
    assert result["step_id"] == "user"
    assert result["errors"]["base"] == "panel_unreachable"


async def test_already_paired_panel_shows_its_own_error(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    """A paired panel refusing /pair/start is not "unreachable"."""
    fake_panel.start_response = (400, {"error": const.PANEL_ERR_ALREADY_PAIRED})
    result = await _init(hass, "user", _manual_input(fake_panel))
    assert result["step_id"] == "user"
    assert result["errors"]["base"] == "already_paired"


async def test_manual_flow_replaces_a_stale_pairing(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    """Re-pairing an unpaired panel replaces its entry's credentials.

    The panel keeps its device id when it is unpaired (on the panel or
    by a rejected identity), so the existing entry must adopt the new
    credentials instead of aborting as "already configured".
    """
    assert (await _pair(hass, fake_panel))["type"] == "create_entry"
    [entry] = hass.config_entries.async_entries(const.DOMAIN)
    old_user_id = entry.data[const.CONF_USER_ID]
    old_token_id = entry.data[const.CONF_REFRESH_TOKEN_ID]

    result = await _pair(hass, fake_panel)
    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"

    [replaced] = hass.config_entries.async_entries(const.DOMAIN)
    assert replaced.entry_id == entry.entry_id
    assert replaced.data[const.CONF_USER_ID] != old_user_id
    assert hass.auth.async_get_refresh_token(old_token_id) is None
    assert await hass.auth.async_get_user(old_user_id) is None
    assert (
        hass.auth.async_get_refresh_token(replaced.data[const.CONF_REFRESH_TOKEN_ID])
        is not None
    )


async def test_zeroconf_discovery_requires_connect_then_pin(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    result = await _init(hass, "zeroconf", _zeroconf_info(fake_panel))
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


async def test_zeroconf_rediscovers_unpaired_panel_as_reauth(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    """A configured panel that advertises again has lost its credentials."""
    assert (await _pair(hass, fake_panel))["type"] == "create_entry"
    [entry] = hass.config_entries.async_entries(const.DOMAIN)
    old_token_id = entry.data[const.CONF_REFRESH_TOKEN_ID]

    result = await _init(hass, "zeroconf", _zeroconf_info(fake_panel))
    assert result["type"] == "abort"
    assert result["reason"] == "reauth_started"

    await hass.async_block_till_done()
    reauth = [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == "reauth"
    ]
    assert len(reauth) == 1
    assert reauth[0]["step_id"] == "pin"

    result = await hass.config_entries.flow.async_configure(
        reauth[0]["flow_id"], {"pin": fake_panel.pin}
    )
    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"

    [replaced] = hass.config_entries.async_entries(const.DOMAIN)
    assert replaced.entry_id == entry.entry_id
    assert hass.auth.async_get_refresh_token(old_token_id) is None
    assert (
        hass.auth.async_get_refresh_token(replaced.data[const.CONF_REFRESH_TOKEN_ID])
        is not None
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("192.168.1.42:8080", "http://192.168.1.42:8080"),
        ("http://panel.local/", "http://panel.local"),
        ("https://[fd00::1]:443", "https://[fd00::1]:443"),
    ],
)
def test_normalise_url_accepts(value: str, expected: str) -> None:
    assert _normalise_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "ftp://panel",
        "http://user:pass@panel",
        "http://panel/some/path",
        "http://panel?query=1",
        "http://panel#fragment",
        "http://panel:notaport",
    ],
)
def test_normalise_url_rejects(value: str) -> None:
    with pytest.raises(ValueError):
        _normalise_url(value)


async def test_options_flow_normalises_demo_service_urls(
    hass: HomeAssistant, paired_panel
) -> None:
    result = await hass.config_entries.options.async_init(paired_panel.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            const.CONF_NOTIFICATION_URL: "192.168.1.10:8099",
            const.CONF_TIME_URL: "http://192.168.1.10:8100/",
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert paired_panel.options[const.CONF_NOTIFICATION_URL] == (
        "http://192.168.1.10:8099"
    )
    assert paired_panel.options[const.CONF_TIME_URL] == "http://192.168.1.10:8100"
