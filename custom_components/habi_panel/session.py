"""The per-panel WebSocket session.

One long-lived session per panel on HA's WebSocket API
(``/api/websocket``). The panel authenticates with the protocol-level
``auth`` handshake using its long-lived access token (a 10-year JWT
issued from its system refresh token); HA resolves the user behind
that token. Our custom commands below are the *only*
application surface of the session:

    ``hello``    first application message; declares the device id.
    ``status``   applied layout revision, session health, last
                 validation error (panel -> HA).

    (``bootstrap`` / ``state`` / ``command`` / ``command_response``
    arrive in phase 2-3 — see ``docs/ha-integration.md`` -> "The
    session (HA side)").

Phase 1 scope: auth/identity check, status tracking, connect/disconnect
tracking. There is intentionally no state push and no layout document
yet — a freshly paired panel stays on its compiled-in UI until the
later phases land (firmware phase 1 behaves the same).
"""

import datetime as dt
import functools
import logging
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from . import const, pairing

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Command schemas. The decorator plumbing below is load-bearing: the
# 2026.x WS API is decorator-based (the old
# async_register_external_message_handler is gone).
#   - websocket_command: tags the handler with its type + schema
#   - ws_require_user(only_system_user=True): the panel-only gate —
#     ordinary HA users (and thus the frontend) cannot reach these
#     commands; the panel's system user can.
#   - async_response: schedules the coroutine, wraps exceptions into
#     error messages.
# ---------------------------------------------------------------------------

HELLO_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_HELLO,
    vol.Required("device"): cv.string,  # the panel's UUID
    vol.Optional("fw_version"): cv.string,
    vol.Optional("caps"): [cv.string],  # e.g. "media" (later phases)
}

STATUS_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_STATUS,
    vol.Optional("applied_revision"): vol.Any(None, cv.positive_int),
    vol.Optional("health"): cv.string,  # "ok" | "degraded" | "safe_mode"
    vol.Optional("last_validation_error"): cv.string,
}

UNPAIR_SCHEMA: Any = {vol.Required("type"): const.TYPE_UNPAIR}


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(HELLO_SCHEMA)
@websocket_api.async_response
async def ws_hello(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """First application message of a session: identity handshake."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_hello(hass, connection, msg)


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(STATUS_SCHEMA)
@websocket_api.async_response
async def ws_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Panel status report (applied revision, health, validation error)."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_status(hass, connection, msg)


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(UNPAIR_SCHEMA)
@websocket_api.async_response
async def ws_unpair(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove the pairing requested from the panel's physical UI."""
    manager: SessionManager = hass.data[const.DOMAIN]
    session = manager.session_for_connection(connection)
    if session is None:
        connection.send_error(
            msg["id"], const.ERR_PROTOCOL_ORDER, "The panel must send hello first"
        )
        return
    connection.send_result(msg["id"])
    hass.async_create_task(
        hass.config_entries.async_remove(session.entry.entry_id),
        "remove unpaired Habi Panel",
    )


async def async_register_session_commands(hass: HomeAssistant) -> None:
    """Register the session's custom commands (called from async_setup)."""
    websocket_api.async_register_command(hass, ws_hello)
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_unpair)


# ---------------------------------------------------------------------------
# Session bookkeeping.
# ---------------------------------------------------------------------------


@dataclass
class PanelStatus:
    """What the panel last reported about itself."""

    applied_revision: int | None = None
    health: str | None = None
    last_validation_error: str | None = None


@dataclass
class PanelSession:
    """A live session for one panel.

    ``connection`` is the authenticated WS ``ActiveConnection``; the
    manager holds at most one session per config entry at a time (a
    reconnect replaces the previous session).
    """

    entry: ConfigEntry
    device_id: str
    connection: websocket_api.ActiveConnection
    status: PanelStatus = field(default_factory=PanelStatus)
    connected_at: dt.datetime | None = None


class SessionManager:
    """Tracks live panel sessions; one per config entry.

    Lives at ``hass.data[const.DOMAIN]``, created in ``async_setup``.
    It is global (not per-entry) because a panel session announces
    itself by *user*, and the entry lookup happens on demand — entries
    are small, and this keeps load/unload order irrelevant.

    Identity model (see docs/ha-integration.md -> "The session"):
    the WS ``auth`` handshake already proves *which* panel is speaking
    (one system user per panel). ``hello`` then checks that the device
    id the panel declares matches the device id stored in that user's
    config entry. Mismatch => reject: error reply, revoke the pairing's
    credentials (the WS auth phase's revoke callback closes the socket);
    the panel's next ``auth`` attempt then fails and it drops back to
    onboarding, where discovery can re-pair it.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._sessions: dict[str, PanelSession] = {}

    # -- lookups used by tests and later phases -------------------------

    def session_for_entry(self, entry_id: str) -> PanelSession | None:
        """The live session for a config entry, if any."""
        return self._sessions.get(entry_id)

    def session_for_connection(
        self, connection: websocket_api.ActiveConnection
    ) -> PanelSession | None:
        """The live session whose WS connection is ``connection``, if any.

        Matching by connection object identity is what keeps a
        stale/old connection from talking to a session that a
        reconnect has already replaced.
        """
        return next(
            (
                session
                for session in self._sessions.values()
                if session.connection is connection
            ),
            None,
        )

    # -- command handlers (bodies are the meat of phase 1) ---------------

    async def handle_hello(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Validate panel identity and establish or refresh its session."""
        entry = next(
            (
                candidate
                for candidate in hass.config_entries.async_entries(const.DOMAIN)
                if candidate.data.get(const.CONF_USER_ID) == connection.user.id
            ),
            None,
        )
        if entry is None:
            connection.send_error(
                msg["id"],
                websocket_api.const.ERR_UNAUTHORIZED,
                "No paired Habi Panel belongs to this user",
            )
            return

        if msg["device"] != entry.data[const.CONF_DEVICE_ID]:
            connection.send_error(
                msg["id"],
                const.ERR_IDENTITY_MISMATCH,
                "The authenticated panel identity does not match the device",
            )
            # Revoke this pairing's credentials (not merely the token on
            # this connection): the panel drops back to onboarding,
            # re-advertises over mDNS, and the discovery starts a
            # reauth flow that re-pairs it.
            await pairing.async_revoke_credentials(hass, entry.data)
            self._sessions.pop(entry.entry_id, None)
            return

        current = self._sessions.get(entry.entry_id)
        if current is None or current.connection is not connection:
            # A reconnect replaces the session; the previous connection is
            # left alone (HA owns its socket) but is now stale: its
            # commands fail the identity check in session_for_connection.
            session = PanelSession(
                entry=entry,
                device_id=msg["device"],
                connection=connection,
                connected_at=dt_util.utcnow(),
            )
            self._sessions[entry.entry_id] = session
            connection.subscriptions["habi_panel"] = functools.partial(
                self._on_connection_closed, entry.entry_id, connection
            )

        connection.send_result(msg["id"], {"ha_version": HA_VERSION})

    async def handle_status(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Merge a partial status report after a successful hello."""
        session = self.session_for_connection(connection)
        if session is None:
            connection.send_error(
                msg["id"],
                const.ERR_PROTOCOL_ORDER,
                "The panel must send hello before status",
            )
            return

        for field_name in (
            "applied_revision",
            "health",
            "last_validation_error",
        ):
            if field_name in msg:
                setattr(session.status, field_name, msg[field_name])
        connection.send_result(msg["id"])

    def _on_connection_closed(
        self,
        entry_id: str,
        connection: websocket_api.ActiveConnection,
    ) -> None:
        """Drop a closing connection without affecting its replacement."""
        session = self._sessions.get(entry_id)
        if session is not None and session.connection is connection:
            self._sessions.pop(entry_id, None)

    def drop_entry(self, entry: ConfigEntry) -> None:
        """Forget a live session while unloading its config entry."""
        self._sessions.pop(entry.entry_id, None)
