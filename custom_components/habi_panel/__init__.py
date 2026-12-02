"""The Habi Panel integration.

Pairs Waveshare ESP32-P4 touch panels over per-panel token-authenticated
WebSocket sessions on HA's WebSocket API. Each panel advertises its
fixed hardware (today two relays); the integration creates matching
switch entities, mirrors the panel's authoritative relay state, sends
state deltas when those switches are operated, and handles panel
commands. It also stores each panel's layout document and bootstraps it
over the session.

Scope:
  - ``async_setup``        one SessionManager per HA instance + the
                           session's WS commands and the admin layout
                           services/commands (pairing/session glue is
                           global; see session.py).
  - ``async_setup_entry``  forwards the switch platform; the panel's
                           relay entities start unavailable until its
                           session sends ``hello``.
  - ``async_unload_entry`` non-destructive: a reload (config-entry
                           update, "Reload integration") must not touch
                           the pairing.
  - ``async_remove_entry`` revokes the panel's credentials and drops its
                           stored layout so a deleted pairing cannot
                           authenticate again.

Design: ``docs/ha-integration.md``.
"""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from . import const, editor, layout_api, pairing, services, session
from .registry import load_registry
from .session import SessionManager

__all__ = ["DATA_KEY"]

DATA_KEY = const.DOMAIN
PLATFORMS = ["switch"]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration: session manager + WS and service surfaces."""
    # The registry is a pinned file loaded once for the process. Read it in
    # the executor so setup never performs blocking I/O on the event loop;
    # SessionManager's cached call then returns immediately.
    await hass.async_add_executor_job(load_registry)
    hass.data[DATA_KEY] = SessionManager(hass)
    await session.async_register_session_commands(hass)
    await layout_api.async_register_layout_commands(hass)
    await services.async_register_services(hass)
    await editor.async_setup_editor(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a paired panel: its relay switches plus live state.

    The session manager resolves config entries on demand (a session
    announces itself by user), so entity platforms can be created before
    the panel connects; they simply start unavailable until ``hello``.
    """
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    manager: SessionManager | None = hass.data.get(const.DOMAIN)
    if manager is not None and manager.session_for_entry(entry.entry_id) is not None:
        # A config-entry reload keeps the live panel session; resume the
        # demo service polling that the unload paused.
        manager.configure_services(entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a paired panel without touching its pairing.

    Unload is routine and reversible (a config-entry update, "Reload
    integration" in the UI), so it must not have side effects: the
    panel keeps its credentials and its live session. Credentials are
    revoked in ``async_remove_entry``, which Home Assistant calls only
    when the entry is deleted.
    """
    manager: SessionManager | None = hass.data.get(const.DOMAIN)
    if manager is not None:
        manager.unload_services(entry.entry_id)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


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
        await manager.async_forget_layout(entry)
    await pairing.async_revoke_credentials(hass, entry.data)
