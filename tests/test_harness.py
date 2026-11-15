"""Prove the test harness itself works before the real tests do.

These checks are independent of the TODO bodies: discovery of the
custom integration, the loopback path to the fake panel, and the WS
``auth`` handshake behaviour (which the session tests build on).
"""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_setup_component

from custom_components.habi_panel import const
from custom_components.habi_panel.session import SessionManager


async def test_integration_is_discoverable(hass: HomeAssistant) -> None:
    """The loader finds the custom integration and async_setup runs."""
    assert await async_setup_component(hass, "websocket_api", {})
    assert await async_setup_component(hass, const.DOMAIN, {})
    assert isinstance(hass.data[const.DOMAIN], SessionManager)


async def test_panel_jwt_passes_the_ws_auth_handshake(
    hass: HomeAssistant,
    setup_habi: bool,
    panel_identity,
    connect_panel,
) -> None:
    """The minted 10-year JWT authenticates on /api/websocket."""
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn._ws.close()


async def test_bogus_token_is_rejected(
    hass: HomeAssistant,
    setup_habi: bool,
    connect_panel,
) -> None:
    """A token the auth store does not know gets ``auth_invalid``."""
    conn = await connect_panel(hass.http.app, None)
    await conn._ws.send_json({"type": "auth", "access_token": "bogus"})
    resp = await conn.next_message()
    assert resp is not None and resp["type"] == "auth_invalid"
    await conn._ws.close()
