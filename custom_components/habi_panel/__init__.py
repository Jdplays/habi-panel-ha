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
  - ``async_unload_entry`` non-destructive: a reload (config-entry
                           update, "Reload integration") must not touch
                           the pairing.
  - ``async_remove_entry`` revokes the panel's credentials so a deleted
                           pairing cannot authenticate again.

Design: ``docs/ha-integration.md``.
"""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from . import const, pairing, session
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
    """Unload a paired panel without touching its pairing.

    Unload is routine and reversible (a config-entry update, "Reload
    integration" in the UI), so it must not have side effects: the
    panel keeps its credentials and its live session. Credentials are
    revoked in ``async_remove_entry``, which Home Assistant calls only
    when the entry is deleted. Phase 2 will unload its platforms here.
    """
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The pairing was deleted: revoke the panel's credentials.

    Revoking the refresh token also invokes Home Assistant's registered
    WebSocket revoke callback, closing any live panel connection; the
    panel's next ``auth`` handshake then fails and it drops back to
    onboarding. The dedicated system user is removed once it owns no
    tokens.
    """
    manager: SessionManager | None = hass.data.get(const.DOMAIN)
    if manager is not None:
        manager.drop_entry(entry)
    await pairing.async_revoke_credentials(hass, entry.data)
