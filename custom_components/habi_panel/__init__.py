"""The Habi Panel integration.

Pairs Waveshare ESP32-P4 touch panels over per-panel token-authenticated
WebSocket sessions on HA's WebSocket API, and (in later phases) feeds
each panel its layout document and live entity state while receiving
its commands.

Phase 1 (this): pairing + session skeleton.
  - ``async_setup``        one SessionManager per HA instance + the
                           session's WS commands (pairing/session glue
                           is global; see session.py).
  - ``async_setup_entry``  no-op for now (phase 2 registers the
                           entity-mapping state listeners here).
  - ``async_unload_entry`` revokes the panel's credentials so a deleted
                           pairing cannot authenticate again.

Design: ``docs/ha-integration.md``.
"""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from . import const, session
from .session import SessionManager

__all__ = ["DATA_KEY"]

DATA_KEY = const.DOMAIN


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration: session manager + WS command surface."""
    hass.data[DATA_KEY] = SessionManager(hass)
    await session.async_register_session_commands(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a paired panel.

    Phase 1 is intentionally a no-op: the session manager resolves
    config entries on demand (a session announces itself by user), so
    nothing here depends on setup order. Phase 2 will use this to
    register the entity-change listeners that feed state deltas.
    """
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a pairing: stop the session and invalidate the token.

    Revoking the refresh token also invokes Home Assistant's registered
    WebSocket revoke callback, closing any live panel connection. The
    dedicated system user is removed once it owns no tokens.
    """
    manager: SessionManager = hass.data[const.DOMAIN]
    manager.drop_entry(entry)

    refresh_token = hass.auth.async_get_refresh_token(
        entry.data[const.CONF_REFRESH_TOKEN_ID]
    )
    if refresh_token is not None:
        hass.auth.async_remove_refresh_token(refresh_token)

    user = await hass.auth.async_get_user(entry.data[const.CONF_USER_ID])
    if user is not None and not user.refresh_tokens:
        await hass.auth.async_remove_user(user)

    return True
