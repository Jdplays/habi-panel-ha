"""The per-panel WebSocket session.

One long-lived session per panel on HA's WebSocket API
(``/api/websocket``). The panel authenticates with the protocol-level
``auth`` handshake using its long-lived access token (a 10-year JWT
issued from its system refresh token); HA resolves the user behind
that token. Our custom commands below are the *only*
application surface of the session:

    ``hello``    first application message; declares the device id and
                 the panel's registry version.
    ``status``   applied layout revision, session health, last
                 validation error (panel -> HA).

    ``bootstrap`` HA -> panel: the stored layout document in a checksum
                 envelope, or ``layout: null`` after a reset.
    ``relay_state`` panel -> HA authoritative relay state.
    ``state``       HA -> panel relay deltas.
    ``media``       HA -> panel cover-art chunks for media cards.

Scope: auth/identity check, status tracking, connect/disconnect
tracking, relay live state, layout delivery (bootstrap on connect,
save-and-push from HA), and media-card artwork.
"""

import asyncio
import base64
import copy
import datetime as dt
import functools
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import (
    cards,
    const,
    demo_services,
    dynamics,
    layout,
    library,
    media,
    pairing,
    state,
)
from .registry import Registry, load_registry

_LOGGER = logging.getLogger(__name__)

SERVICE_POLL_INTERVAL = dt.timedelta(seconds=2)

# Documents are size-checked during library preflight before the library is
# persisted. Use a revision with more digits than any real save will reach so
# the byte count cannot be smaller than the final document's.
LAYOUT_REVISION_SIZE_PROBE = 2_147_483_647


def relay_signal(entry_id: str) -> str:
    """Dispatcher signal fired when a panel's relay state changes."""
    return f"{const.DOMAIN}_relays_{entry_id}"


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

CAPABILITIES_SCHEMA: Any = vol.Schema(
    {
        vol.Optional(const.CAP_RELAYS): vol.All(
            int, vol.Range(min=0, max=const.MAX_RELAYS)
        )
    },
    extra=vol.ALLOW_EXTRA,
)

HELLO_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_HELLO,
    vol.Required("device"): cv.string,  # the panel's UUID
    vol.Optional("fw_version"): cv.string,
    vol.Optional("registry_version"): cv.string,
    vol.Optional("caps"): [cv.string],  # e.g. "media" (later phases)
    vol.Optional("capabilities"): CAPABILITIES_SCHEMA,
}

STATUS_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_STATUS,
    vol.Optional("applied_revision"): vol.Any(None, cv.positive_int),
    vol.Optional("registry_version"): cv.string,
    vol.Optional("health"): cv.string,  # "ok" | "degraded" | "safe_mode"
    vol.Optional("last_validation_error"): cv.string,
}

RELAY_STATE_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_RELAY_STATE,
    vol.Required("relays"): vol.All(
        [cv.boolean], vol.Length(min=0, max=const.MAX_RELAYS)
    ),
}

UNPAIR_SCHEMA: Any = {vol.Required("type"): const.TYPE_UNPAIR}

DISMISS_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_DISMISS,
    vol.Required("screen"): cv.string,
    vol.Required("mode"): cv.string,
}

CARD_ACTION_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_ACTION,
    vol.Required("card"): cv.string,
    vol.Required("action"): vol.In(sorted(cards.PANEL_ACTIONS)),
    vol.Optional("value"): vol.Coerce(float),
}

NOTIFICATION_ACTION_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_NOTIFICATION_ACTION,
    vol.Required("action"): vol.In(("dismiss", "clear")),
    vol.Optional("notification_id"): cv.string,
}

TIMER_ACTION_SCHEMA: Any = {
    vol.Required("type"): const.TYPE_TIMER_ACTION,
    vol.Required("action"): vol.In(("start", "cancel", "clear")),
    vol.Optional("timer_id"): cv.string,
    vol.Optional("name"): cv.string,
    vol.Optional("seconds"): vol.All(int, vol.Range(min=1, max=86400)),
}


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
@websocket_api.websocket_command(RELAY_STATE_SCHEMA)
@websocket_api.async_response
async def ws_relay_state(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Panel reports its authoritative relay state (on connect or after a tap)."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_relay_state(hass, connection, msg)


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(CARD_ACTION_SCHEMA)
@websocket_api.async_response
async def ws_card_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A card tap asks Home Assistant to operate its configured entity."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_card_action(hass, connection, msg)


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(NOTIFICATION_ACTION_SCHEMA)
@websocket_api.async_response
async def ws_notification_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Dismiss or clear notifications in the demo service."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_notification_action(hass, connection, msg)


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(TIMER_ACTION_SCHEMA)
@websocket_api.async_response
async def ws_timer_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start or cancel a timer in the demo service."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.handle_timer_action(hass, connection, msg)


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


@websocket_api.ws_require_user(only_system_user=True)
@websocket_api.websocket_command(DISMISS_SCHEMA)
@websocket_api.async_response
async def ws_dismiss(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The panel dismissed a dynamic-mode rule it was showing."""
    manager: SessionManager = hass.data[const.DOMAIN]
    session = manager.session_for_connection(connection)
    if session is None:
        connection.send_error(
            msg["id"],
            const.ERR_PROTOCOL_ORDER,
            "The panel must send hello before dismissing a rule",
        )
        return
    dismissed = manager.handle_dynamics_dismiss(
        session.entry,
        msg["screen"],
        msg["mode"],
    )
    connection.send_result(msg["id"], {"dismissed": dismissed})


async def async_register_session_commands(hass: HomeAssistant) -> None:
    """Register the session's custom commands (called from async_setup)."""
    websocket_api.async_register_command(hass, ws_hello)
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_relay_state)
    websocket_api.async_register_command(hass, ws_card_action)
    websocket_api.async_register_command(hass, ws_notification_action)
    websocket_api.async_register_command(hass, ws_timer_action)
    websocket_api.async_register_command(hass, ws_dismiss)
    websocket_api.async_register_command(hass, ws_unpair)


# ---------------------------------------------------------------------------
# Session bookkeeping.
# ---------------------------------------------------------------------------


@dataclass
class PanelStatus:
    """What the panel last reported about itself."""

    applied_revision: int | None = None
    registry_version: str | None = None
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
    capabilities: dict[str, Any] = field(default_factory=dict)
    registry_version: str | None = None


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
        self.registry: Registry = load_registry()
        self.layout_store = layout.LayoutStore(hass)
        self.library_store = library.LibraryStore(hass)
        self._layout_locks: dict[str, asyncio.Lock] = {}
        self._library_lock = asyncio.Lock()
        self._sessions: dict[str, PanelSession] = {}
        # Relay state is owned by the panel and survives a dropped session:
        # the entity keeps its last known value (shown unavailable while
        # offline) and the panel's post-hello report corrects it.
        self._relay_states: dict[str, list[bool]] = {}
        # Per-panel card metadata and entity subscriptions. The layout
        # document is the source of truth; these caches are rebuilt on
        # connect/save/reset.
        self._card_configs: dict[str, dict[str, cards.CardConfig]] = {}
        self._card_unsub: dict[str, Callable[[], None]] = {}
        self._media_clock_unsub: dict[str, Callable[[], None]] = {}
        # Cover art: the last identity sent per (entry, card), the next
        # stream id per card, the identity each in-flight task is fetching,
        # and at most one task per card (a changed identity replaces it).
        self._artwork: dict[tuple[str, str], str] = {}
        self._artwork_streams: dict[tuple[str, str], int] = {}
        self._artwork_pending: dict[tuple[str, str], str] = {}
        self._artwork_tasks: dict[tuple[str, str], asyncio.Task[None]] = {}
        # Header clock/weather/temperature data. The clock is re-sent on a
        # timer; the entity subscriptions cover weather and temperatures.
        self._header_configs: dict[str, dict[str, str | None]] = {}
        self._header_unsub: dict[str, Callable[[], None]] = {}
        self._header_clock_unsub: dict[str, Callable[[], None]] = {}
        # Demo notification/time services: polled only while a panel has
        # a live session, because the panel is the only consumer.
        self._service_unsub: dict[str, Callable[[], None]] = {}
        self._service_locks: dict[str, asyncio.Lock] = {}
        self._service_last_notifications: dict[str, list[dict[str, str]]] = {}
        # One dynamics runtime per connected/assigned panel. It evaluates
        # library rules and pushes presentations over the live session.
        self._dynamics: dict[str, dynamics.DynamicsController] = {}
        self._dynamics_signatures: dict[str, str] = {}

    # -- relay state ----------------------------------------------------

    @staticmethod
    def relay_count(entry: ConfigEntry) -> int:
        """How many relays the paired panel advertised."""
        capabilities = entry.data.get(const.CONF_CAPABILITIES)
        if isinstance(capabilities, dict):
            relays = capabilities.get(const.CAP_RELAYS)
            if (
                isinstance(relays, int)
                and not isinstance(relays, bool)
                and 0 <= relays <= const.MAX_RELAYS
            ):
                return relays
        return const.DEFAULT_RELAY_COUNT

    def relay_states(self, entry_id: str) -> list[bool]:
        """The last reported relay states for an entry (all off initially)."""
        return self._relay_states.setdefault(entry_id, [False] * const.MAX_RELAYS)

    def is_connected(self, entry_id: str) -> bool:
        """Whether this entry currently has a live panel session."""
        return entry_id in self._sessions

    def _notify_layout_updated(self, entry_id: str) -> None:
        """Tell the editor page that a panel's layout status changed."""
        self.hass.bus.async_fire(const.EVENT_LAYOUT_UPDATED, {"entry_id": entry_id})

    def _ensure_relay_states(self, entry: ConfigEntry) -> list[bool]:
        """Trim/extend the cached state to the panel's advertised count."""
        states = self.relay_states(entry.entry_id)
        count = self.relay_count(entry)
        if len(states) != count:
            states = (states + [False] * count)[:count]
            self._relay_states[entry.entry_id] = states
        return states

    async def async_set_relay(
        self, entry: ConfigEntry, relay: int, enabled: bool
    ) -> None:
        """Send a relay change from Home Assistant to the panel.

        The panel owns the hardware, so this is a delta, not a command:
        the panel applies it to the GPIO and its next ``relay_state``
        report (or the reconnect report) is authoritative. We update
        the local cache optimistically so the HA UI responds promptly.
        """
        session = self.session_for_entry(entry.entry_id)
        if session is None:
            raise HomeAssistantError("The Habi Panel is offline")
        states = self._ensure_relay_states(entry)
        if not 0 <= relay < len(states):
            raise HomeAssistantError(f"Relay {relay + 1} does not exist")
        states[relay] = enabled
        session.connection.send_message(
            {"type": const.TYPE_STATE, "relays": list(states)}
        )
        async_dispatcher_send(self.hass, relay_signal(entry.entry_id))

    # -- layout document -------------------------------------------------

    def _registry_matches(self, session: PanelSession) -> bool:
        """Whether the vendored registry describes this panel's build.

        A panel that predates the registry contract (no version in
        ``hello``) is assumed to match: it ignores bootstrap messages
        anyway, and the next firmware adds the field.
        """
        return (
            session.registry_version is None
            or session.registry_version == self.registry.version
        )

    def _layout_lock(self, entry_id: str) -> asyncio.Lock:
        """Serialize read-modify-write of one panel's layout document."""
        return self._layout_locks.setdefault(entry_id, asyncio.Lock())

    async def async_get_layout(self, entry: ConfigEntry) -> dict[str, Any] | None:
        """The stored layout document, or ``None`` when HA has none."""
        return await self.layout_store.async_load(entry.entry_id)

    def layout_state(self, entry_id: str) -> dict[str, Any]:
        """What the panel last reported, for the editor's revision indicator."""
        session = self.session_for_entry(entry_id)
        if session is None:
            return {
                "connected": False,
                "applied_revision": None,
                "registry_version": None,
                "health": None,
                "last_validation_error": None,
            }
        return {
            "connected": True,
            "applied_revision": session.status.applied_revision,
            "registry_version": session.registry_version or self.registry.version,
            "health": session.status.health,
            "last_validation_error": session.status.last_validation_error,
        }

    async def async_save_layout(
        self, entry: ConfigEntry, document: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Validate, store, and push a document.

        The revision is assigned here (never by the caller) so the
        stored sequence is monotonic per panel. Returns the saved
        document and whether it reached a live panel.
        """
        return await self._async_save_document(entry, document)

    async def _async_save_document(
        self,
        entry: ConfigEntry,
        document: dict[str, Any],
        *,
        revision: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Validate, store, and push one panel document."""
        if not isinstance(document, dict):
            raise layout.LayoutError("document: expected an object")

        async with self._layout_lock(entry.entry_id):
            if revision is None:
                revision = (
                    await self.layout_store.async_last_revision(entry.entry_id) + 1
                )
            device_id = entry.data[const.CONF_DEVICE_ID]
            candidate = layout.strip_legacy_chrome(document)
            candidate["schema_version"] = const.LAYOUT_SCHEMA_VERSION
            candidate["revision"] = revision
            candidate["device"] = device_id

            layout.validate_document(candidate, self.registry, device_id)
            await self.layout_store.async_save(entry.entry_id, candidate)
            pushed = await self._async_push_layout(entry, candidate)
            if pushed:
                self.configure_cards(entry, candidate)
                self.configure_header(entry, candidate)
            else:
                self.unload_cards(entry.entry_id)
                self.unload_header(entry.entry_id)
            self._notify_layout_updated(entry.entry_id)
            return candidate, pushed

    async def async_reset_layout(self, entry: ConfigEntry) -> bool:
        """Forget the stored document and tell a live panel to revert.

        The reset bootstrap carries no layout, so the panel clears its
        persisted document and loads its compiled-in default screen. The
        marker is stored so a panel that is offline receives it on its
        next connection.
        """
        async with self._layout_lock(entry.entry_id):
            await self.layout_store.async_mark_reset(entry.entry_id)
        session = self.session_for_entry(entry.entry_id)
        pushed = session is not None
        if session is not None:
            session.connection.send_message(layout.encode_reset())
        self.unload_cards(entry.entry_id)
        self.unload_header(entry.entry_id)
        self.unload_dynamics(entry.entry_id)
        self._notify_layout_updated(entry.entry_id)
        return pushed

    async def async_forget_layout(self, entry: ConfigEntry) -> None:
        """Drop the stored document and unassign the panel's display.

        The logical display and its local screens are kept: replacing or
        re-pairing a panel only changes the assignment.
        """
        async with self._layout_lock(entry.entry_id):
            await self.layout_store.async_remove(entry.entry_id)
        self.unload_dynamics(entry.entry_id)

        async with self._library_lock:
            stored = await self._async_ensure_library_locked()
            displays = stored.get("displays")
            if not isinstance(displays, dict):
                return
            changed = False
            for display in displays.values():
                if (
                    isinstance(display, dict)
                    and display.get("panel_entry_id") == entry.entry_id
                ):
                    display["panel_entry_id"] = None
                    changed = True
            if not changed:
                return
            revision = stored.get("revision")
            if not isinstance(revision, int) or isinstance(revision, bool):
                revision = 0
            stored["revision"] = revision + 1
            await self.library_store.async_save(stored)
            self.hass.bus.async_fire(
                const.EVENT_LIBRARY_UPDATED,
                {"revision": stored["revision"]},
            )

    # -- shared screen library -------------------------------------------

    def _relay_entities(self, entry: ConfigEntry) -> list[str | None]:
        """The panel's relay switch entity ids, in relay order.

        The library stores only a relay index; assembly resolves it to the
        assigned panel's ``switch`` entity. Missing entities stay ``None`` so
        an assembly that uses them fails with a clear error.
        """
        registry = er.async_get(self.hass)
        device_id = entry.data.get(const.CONF_DEVICE_ID)
        entities: list[str | None] = []
        relay_count = min(self.relay_count(entry), const.MAX_BUILTIN_RELAYS)
        for index in range(1, relay_count + 1):
            entity_id = None
            if isinstance(device_id, str) and device_id:
                entity_id = registry.async_get_entity_id(
                    "switch",
                    const.DOMAIN,
                    f"{device_id}_relay_{index}",
                )
            entities.append(entity_id)
        return entities

    def _relay_rows(self, entry: ConfigEntry) -> list[dict[str, Any]]:
        """Existing relay entities for the editor's built-in relay picker."""
        return [
            {"index": index, "entity_id": entity_id}
            for index, entity_id in enumerate(
                self._relay_entities(entry),
                start=1,
            )
            if entity_id is not None
        ]

    async def _async_panel_rows(
        self,
        entries: list[ConfigEntry],
        library_document: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """The editor-facing panel list, including its display assignment."""
        displays = library_document.get("displays")
        if not isinstance(displays, dict):
            displays = {}
        by_entry = {
            display.get("panel_entry_id"): display
            for display in displays.values()
            if isinstance(display, dict)
            and isinstance(display.get("panel_entry_id"), str)
        }
        rows: list[dict[str, Any]] = []
        for entry in entries:
            document = await self.layout_store.async_load(entry.entry_id)
            display = by_entry.get(entry.entry_id)
            connected = self.is_connected(entry.entry_id)
            rows.append(
                {
                    "entry_id": entry.entry_id,
                    "name": entry.title,
                    "device_id": entry.data.get(const.CONF_DEVICE_ID),
                    **self.layout_state(entry.entry_id),
                    "online": connected,
                    "has_layout": document is not None,
                    "is_reset": await self.layout_store.async_is_reset(entry.entry_id),
                    "assigned_display_id": (
                        display.get("id") if isinstance(display, dict) else None
                    ),
                    "display": (
                        copy.deepcopy(display) if isinstance(display, dict) else None
                    ),
                    "relays": self._relay_rows(entry),
                }
            )
        return rows

    async def _async_ensure_library_locked(self) -> dict[str, Any]:
        """Return the library, migrating a stored older schema.

        The caller holds :attr:`_library_lock`. A stored v1 library is
        upgraded to logical displays; a v2 library only gains the schema
        marker. In both cases the upgraded library is saved in place.
        Otherwise the first read merges the legacy per-panel documents into
        a current library.
        """
        entries = list(self.hass.config_entries.async_entries(const.DOMAIN))
        entry_names = {entry.entry_id: entry.title for entry in entries}
        stored = await self.library_store.async_load()
        if stored is not None:
            if stored.get("schema_version") == const.LIBRARY_SCHEMA_VERSION:
                return stored
            if stored.get("schema_version") == 1:
                migrated = library.migrate_v1_library(stored, entry_names)
            elif stored.get("schema_version") == 2:
                migrated = library.migrate_v2_library(stored)
            else:
                return stored
            known_ids = {entry.entry_id for entry in entries}
            displays = migrated.get("displays")
            if isinstance(displays, dict):
                for display in displays.values():
                    if not isinstance(display, dict):
                        continue
                    panel_entry_id = display.get("panel_entry_id")
                    if (
                        isinstance(panel_entry_id, str)
                        and panel_entry_id not in known_ids
                    ):
                        display["panel_entry_id"] = None
            await self.library_store.async_save(migrated)
            _LOGGER.info(
                "Migrated the shared screen library to schema %s",
                const.LIBRARY_SCHEMA_VERSION,
            )
            return migrated

        documents: dict[str, dict[str, Any] | None] = {}
        for entry in entries:
            documents[entry.entry_id] = await self.layout_store.async_load(
                entry.entry_id
            )
        if not any(document is not None for document in documents.values()):
            return library.empty_library()

        migrated = library.migrate_from_panel_documents(
            documents,
            self.registry,
            entry_names,
        )
        await self.library_store.async_save(migrated)
        _LOGGER.info(
            "Migrated %s screens from per-panel documents into the shared library",
            len(migrated["screens"]),
        )
        return migrated

    async def _async_ensure_library(self) -> dict[str, Any]:
        """Return the library, migrating stored per-panel documents if needed."""
        async with self._library_lock:
            return await self._async_ensure_library_locked()

    async def async_get_library(self) -> dict[str, Any]:
        """Return the shared library and the editor-facing panel rows."""
        library_document = await self._async_ensure_library()
        entries = list(self.hass.config_entries.async_entries(const.DOMAIN))
        return {
            "library": library_document,
            "panels": await self._async_panel_rows(entries, library_document),
        }

    @staticmethod
    def _display_for_entry(
        library_document: dict[str, Any],
        entry_id: str,
    ) -> tuple[str, dict[str, Any]] | None:
        """Find the display assigned to a config entry."""
        displays = library_document.get("displays")
        if not isinstance(displays, dict):
            return None
        for display_id, display in displays.items():
            if (
                isinstance(display_id, str)
                and isinstance(display, dict)
                and display.get("panel_entry_id") == entry_id
            ):
                return display_id, display
        return None

    def _normalized_library(
        self,
        library_document: dict[str, Any],
        entries: list[ConfigEntry],
    ) -> dict[str, Any]:
        """Copy the library, normalising display objects in place.

        The input shape is preserved so validation still rejects unknown
        top-level keys and malformed display collections. Only display
        entries that are objects are normalised; stale assignments become
        null without dropping the display.
        """
        known_ids = {entry.entry_id for entry in entries}
        prepared = copy.deepcopy(library_document)
        displays = prepared.get("displays")
        if isinstance(displays, dict):
            for display_id, display in displays.items():
                if not isinstance(display_id, str) or not isinstance(display, dict):
                    continue
                clean = library.normalize_display(display, display_id)
                panel_entry_id = clean.get("panel_entry_id")
                if isinstance(panel_entry_id, str) and panel_entry_id not in known_ids:
                    clean["panel_entry_id"] = None
                displays[display_id] = clean
        return prepared

    async def _async_library_result(
        self,
        entries: list[ConfigEntry],
        saved: dict[str, Any],
        results: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Fire the update event and build the editor response envelope."""
        revision = saved.get("revision", 0)
        self.hass.bus.async_fire(
            const.EVENT_LIBRARY_UPDATED,
            {"revision": revision},
        )
        return {
            "library": saved,
            "panels": await self._async_panel_rows(entries, saved),
            "results": results,
        }

    async def _async_save_library_locked(
        self,
        library_document: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate, store, and publish a library. Caller holds the lock."""
        entries = list(self.hass.config_entries.async_entries(const.DOMAIN))
        known_ids = {entry.entry_id for entry in entries}
        prepared = self._normalized_library(library_document, entries)
        library.validate_library(prepared, self.registry, known_ids)

        current = await self._async_ensure_library_locked()
        previous = current.get("revision")
        if not isinstance(previous, int) or isinstance(previous, bool):
            previous = 0
        saved = {
            "schema_version": const.LIBRARY_SCHEMA_VERSION,
            "revision": previous + 1,
            "screens": prepared["screens"],
            "displays": prepared["displays"],
        }

        assigned: dict[str, str] = {}
        for display_id, display in saved["displays"].items():
            if not isinstance(display, dict):
                continue
            entry_id = display.get("panel_entry_id")
            if isinstance(entry_id, str):
                assigned[entry_id] = display_id

        # Build and validate every panel document before persisting the
        # library, so one bad display cannot leave the store ahead of the
        # panels it describes.
        documents: dict[str, dict[str, Any]] = {}
        for entry in entries:
            display_id = assigned.get(entry.entry_id)
            if display_id is None:
                continue
            device_id = entry.data[const.CONF_DEVICE_ID]
            document = library.assemble_document(
                saved,
                display_id,
                device_id,
                LAYOUT_REVISION_SIZE_PROBE,
                self._relay_entities(entry),
            )
            layout.validate_document(document, self.registry, device_id)
            documents[entry.entry_id] = document

        await self.library_store.async_save(saved)

        previously_assigned = {
            display.get("panel_entry_id")
            for display in current.get("displays", {}).values()
            if isinstance(display, dict)
            and isinstance(display.get("panel_entry_id"), str)
        }
        results: dict[str, dict[str, Any]] = {}
        for entry in entries:
            display_id = assigned.get(entry.entry_id)
            if display_id is not None:
                applied, pushed = await self._async_save_document(
                    entry,
                    documents[entry.entry_id],
                )
                results[entry.entry_id] = {
                    "pushed": pushed,
                    "revision": applied["revision"],
                }
                # Keep the runtime even when the panel is offline or its
                # registry does not match; sends are gated, and the state
                # (dismissals, held activations) must survive until it returns.
                self._configure_dynamics(entry, saved)
            elif entry.entry_id in previously_assigned:
                # Explicitly unassigned: return the panel to its compiled UI.
                pushed = await self.async_reset_layout(entry)
                results[entry.entry_id] = {
                    "pushed": pushed,
                    "revision": await self.layout_store.async_last_revision(
                        entry.entry_id
                    ),
                }
                self.unload_dynamics(entry.entry_id)
            else:
                # A panel that was never assigned is left untouched, but any
                # stale runtime from an earlier assignment must stop.
                self.unload_dynamics(entry.entry_id)

        return await self._async_library_result(entries, saved, results)

    async def async_save_library(
        self, library_document: dict[str, Any]
    ) -> dict[str, Any]:
        """Validate, store, and publish a shared library to every panel."""
        if not isinstance(library_document, dict):
            raise layout.LayoutError("library: expected an object")

        async with self._library_lock:
            return await self._async_save_library_locked(library_document)

    async def async_tailor_screen(
        self,
        display_id: str,
        screen_id: str,
    ) -> dict[str, Any]:
        """Clone a global screen into a display-local copy and save."""
        async with self._library_lock:
            current = await self._async_ensure_library_locked()
            updated, new_screen_id = library.tailor_screen(
                current,
                display_id,
                screen_id,
            )
            result = await self._async_save_library_locked(updated)
        result["screen_id"] = new_screen_id
        return result

    async def async_promote_screen(self, screen_id: str) -> dict[str, Any]:
        """Promote a local or archived screen to global and save."""
        async with self._library_lock:
            current = await self._async_ensure_library_locked()
            updated = library.promote_screen(current, screen_id)
            return await self._async_save_library_locked(updated)

    async def async_restore_screen(
        self,
        screen_id: str,
        display_id: str,
    ) -> dict[str, Any]:
        """Restore an archived screen to a display and save."""
        async with self._library_lock:
            current = await self._async_ensure_library_locked()
            updated = library.restore_screen(current, screen_id, display_id)
            return await self._async_save_library_locked(updated)

    async def async_duplicate_screen(
        self,
        screen_id: str,
        scope: str = const.SCREEN_SCOPE_GLOBAL,
        display_id: str | None = None,
    ) -> dict[str, Any]:
        """Duplicate a screen as global or display-local and save."""
        async with self._library_lock:
            current = await self._async_ensure_library_locked()
            updated, new_screen_id = library.duplicate_screen(
                current,
                screen_id,
                scope,
                display_id,
            )
            result = await self._async_save_library_locked(updated)
        result["screen_id"] = new_screen_id
        return result

    async def async_delete_screen(self, screen_id: str) -> dict[str, Any]:
        """Delete a screen, repair displays, and save."""
        async with self._library_lock:
            current = await self._async_ensure_library_locked()
            updated = library.delete_screen(current, screen_id)
            return await self._async_save_library_locked(updated)

    async def async_reset_library(
        self,
        display_id: str | None = None,
        entry_id: str | None = None,
    ) -> dict[str, Any]:
        """Remove one display (or the whole library) and reset its panel.

        ``display_id`` is preferred; the legacy ``entry_id`` still works and
        resolves to the display currently assigned to that config entry.
        """
        entries = list(self.hass.config_entries.async_entries(const.DOMAIN))
        by_entry = {entry.entry_id: entry for entry in entries}
        results: dict[str, dict[str, Any]] = {}

        async with self._library_lock:
            if display_id is None and entry_id is None:
                await self.library_store.async_remove()
                saved = library.empty_library()
                for entry in entries:
                    pushed = await self.async_reset_layout(entry)
                    results[entry.entry_id] = {
                        "pushed": pushed,
                        "revision": await self.layout_store.async_last_revision(
                            entry.entry_id
                        ),
                    }
                return await self._async_library_result(entries, saved, results)

            current = await self._async_ensure_library_locked()
            displays = current.get("displays")
            known_displays = displays if isinstance(displays, dict) else {}
            if (
                display_id is not None
                and entry_id is None
                and display_id not in known_displays
                and display_id in by_entry
            ):
                # Backwards compatibility: the old positional argument was a
                # config entry id, not a display id.
                entry_id = display_id
                display_id = None
            if display_id is None and entry_id is not None:
                found = self._display_for_entry(current, entry_id)
                display_id = found[0] if found is not None else None

            # ``display_id`` wins: ``entry_id`` is only the legacy fallback
            # when no display id was supplied.
            assigned_entry_id: str | None = entry_id if display_id is None else None
            if display_id is not None:
                displays = current.get("displays")
                display = (
                    displays.get(display_id) if isinstance(displays, dict) else None
                )
                if not isinstance(display, dict):
                    raise layout.LayoutError(
                        f"library.displays.{display_id}: unknown display {display_id!r}"
                    )
                panel_entry_id = display.get("panel_entry_id")
                if isinstance(panel_entry_id, str):
                    assigned_entry_id = panel_entry_id
                saved = library.archive_display_screens(current, display_id)
                revision = current.get("revision")
                if not isinstance(revision, int) or isinstance(revision, bool):
                    revision = 0
                saved["revision"] = revision + 1
                screens = saved.get("screens")
                if isinstance(screens, list) and screens:
                    await self.library_store.async_save(saved)
                else:
                    await self.library_store.async_remove()
                    saved = library.empty_library()
            else:
                # Legacy entry that has no display: just reset the panel.
                saved = current

            if assigned_entry_id is not None:
                entry = by_entry.get(assigned_entry_id)
                if entry is not None:
                    pushed = await self.async_reset_layout(entry)
                    results[assigned_entry_id] = {
                        "pushed": pushed,
                        "revision": await self.layout_store.async_last_revision(
                            entry.entry_id
                        ),
                    }

        return await self._async_library_result(entries, saved, results)

    async def _async_send_bootstrap(
        self, entry: ConfigEntry, session: PanelSession
    ) -> bool:
        """Send the stored document (or reset) after ``hello``."""
        if await self.layout_store.async_is_reset(entry.entry_id):
            session.connection.send_message(layout.encode_reset())
            return True

        document = await self.layout_store.async_load(entry.entry_id)
        if document is None:
            return False

        device_id = entry.data[const.CONF_DEVICE_ID]
        try:
            layout.validate_document(document, self.registry, device_id)
        except layout.LayoutError as err:
            _LOGGER.error(
                "Stored layout for %s is invalid and was not sent: %s",
                entry.entry_id,
                err,
            )
            return False

        return await self._async_push_layout(entry, document)

    async def _async_push_layout(
        self, entry: ConfigEntry, document: dict[str, Any]
    ) -> bool:
        """Push a document to a live panel whose registry matches ours."""
        session = self.session_for_entry(entry.entry_id)
        if session is None:
            return False
        if not self._registry_matches(session):
            _LOGGER.warning(
                "Panel %s reports registry %s but this integration has %s; "
                "layout not pushed (update the panel firmware)",
                entry.entry_id,
                session.registry_version,
                self.registry.version,
            )
            return False
        session.connection.send_message(layout.encode_bootstrap(document))
        return True

    # -- Home Assistant-owned card data ---------------------------------

    def configure_cards(
        self, entry: ConfigEntry, document: dict[str, Any] | None
    ) -> None:
        """(Re)build entity subscriptions and push the current card values."""
        self.unload_cards(entry.entry_id)
        configs = cards.collect_cards(document)
        if not configs:
            return

        self._card_configs[entry.entry_id] = {card.id: card for card in configs}
        entities = sorted(
            {
                entity
                for card in configs
                for entity in (card.entity, card.popup_entity)
                if entity
            }
        )
        if entities:
            self._card_unsub[entry.entry_id] = async_track_state_change_event(
                self.hass,
                entities,
                functools.partial(self._handle_card_entity_change, entry.entry_id),
            )
        if any(card.component == "media_card" for card in configs):
            # Media position advances without an entity state change; tick
            # only while something is playing (the callback filters).
            self._media_clock_unsub[entry.entry_id] = async_track_time_interval(
                self.hass,
                functools.partial(self._tick_media_cards, entry),
                dt.timedelta(seconds=1),
            )
        self._send_card_snapshot(entry)
        self._schedule_media_artwork(entry)

    def unload_cards(self, entry_id: str) -> None:
        """Stop tracking entities for a panel and forget its card map."""
        unsubscribe = self._card_unsub.pop(entry_id, None)
        if unsubscribe is not None:
            unsubscribe()
        media_clock = self._media_clock_unsub.pop(entry_id, None)
        if media_clock is not None:
            media_clock()
        self._card_configs.pop(entry_id, None)
        self._unload_artwork(entry_id)

    def configure_header(
        self, entry: ConfigEntry, document: dict[str, Any] | None
    ) -> None:
        """(Re)subscribe to header entities and start the clock push."""
        self.unload_header(entry.entry_id)
        config = state.collect_header(document)
        self._header_configs[entry.entry_id] = config
        resolved = state.resolve_header_entities(self.hass, entry, config)
        entities = sorted(
            {entity for entity in resolved.values() if entity is not None}
        )
        if entities:
            self._header_unsub[entry.entry_id] = async_track_state_change_event(
                self.hass,
                entities,
                functools.partial(self._handle_header_change, entry.entry_id),
            )
        self._header_clock_unsub[entry.entry_id] = async_track_time_interval(
            self.hass,
            functools.partial(self._send_header, entry),
            dt.timedelta(minutes=1),
        )
        self._send_header(entry)

    def unload_header(self, entry_id: str) -> None:
        """Stop header subscriptions for a panel."""
        unsubscribe = self._header_unsub.pop(entry_id, None)
        if unsubscribe is not None:
            unsubscribe()
        clock_unsubscribe = self._header_clock_unsub.pop(entry_id, None)
        if clock_unsubscribe is not None:
            clock_unsubscribe()
        self._header_configs.pop(entry_id, None)

    @callback
    def _send_header(self, entry: ConfigEntry, _now: dt.datetime | None = None) -> None:
        """Push the current clock, weather, and temperatures to the panel.

        ``async_track_time_interval`` calls this with the current time, and
        the session/save paths call it directly; the extra argument is
        accepted so the minute timer can drive the panel clock.
        """
        session = self.session_for_entry(entry.entry_id)
        if session is None:
            return
        config = self._header_configs.get(entry.entry_id, {})
        session.connection.send_message(
            {
                "type": const.TYPE_HEADER,
                **state.header_payload(self.hass, entry, config),
            }
        )

    @callback
    def _handle_header_change(self, entry_id: str, event: Any) -> None:
        """A header entity changed: push a fresh header snapshot."""
        session = self.session_for_entry(entry_id)
        if session is not None:
            self._send_header(session.entry)

    # -- demo notifications and timers ----------------------------------

    def _service_config(self, entry: ConfigEntry) -> tuple[str, str]:
        """The notification and time service roots for this panel."""
        return (
            demo_services.base_url(
                entry.options.get(const.CONF_NOTIFICATION_URL),
                const.DEFAULT_NOTIFICATION_URL,
            ),
            demo_services.base_url(
                entry.options.get(const.CONF_TIME_URL),
                const.DEFAULT_TIME_URL,
            ),
        )

    def _schedule_service_poll(
        self, entry: ConfigEntry, _now: dt.datetime | None = None
    ) -> None:
        """Schedule a poll from the interval callback.

        Home Assistant 2026.8.x calls interval callbacks synchronously and
        does not await coroutine functions. Scheduling the task here keeps
        this working on older and newer versions.
        """
        self.hass.add_job(self._poll_services, entry)

    def configure_services(self, entry: ConfigEntry) -> None:
        """Start polling the demo services while this panel is connected."""
        self.unload_services(entry.entry_id)
        notifications_url, timers_url = self._service_config(entry)
        _LOGGER.debug(
            "Demo services for %s: notifications=%s timers=%s",
            entry.entry_id,
            notifications_url,
            timers_url,
        )
        self._service_unsub[entry.entry_id] = async_track_time_interval(
            self.hass,
            functools.partial(self._schedule_service_poll, entry),
            SERVICE_POLL_INTERVAL,
        )
        self._schedule_service_poll(entry)

    def unload_services(self, entry_id: str) -> None:
        """Stop polling the demo services for a panel."""
        unsubscribe = self._service_unsub.pop(entry_id, None)
        if unsubscribe is not None:
            unsubscribe()
        self._service_locks.pop(entry_id, None)
        self._service_last_notifications.pop(entry_id, None)

    # -- dynamic screen modes -------------------------------------------

    @staticmethod
    def _dynamics_signature(
        library_document: dict[str, Any],
        display_id: str,
    ) -> str:
        """The parts of a display's screens that affect the runtime.

        Card titles and other live metadata do not matter; ids, base rects,
        modes, and rules do. A save that leaves this slice unchanged keeps the
        existing controller, so dismissals and transient activations survive.
        """
        screens = library.display_screens(library_document, display_id)
        relevant: dict[str, Any] = {}
        for screen_id, screen in screens.items():
            instances = screen.get("instances")
            relevant[screen_id] = {
                "instances": [
                    {
                        key: instance.get(key)
                        for key in ("id", "component", "x", "y", "w", "h")
                    }
                    for instance in (instances if isinstance(instances, list) else [])
                    if isinstance(instance, dict)
                ],
                "modes": screen.get("modes"),
                "rules": screen.get("rules"),
            }
        return f"{display_id}:{json.dumps(relevant, sort_keys=True, default=str)}"

    def _configure_dynamics(
        self,
        entry: ConfigEntry,
        library_document: dict[str, Any],
    ) -> None:
        """(Re)build the rule runtime for a panel from the shared library.

        The controller survives reconnects and library saves that do not
        change its display slice; it is only rebuilt when the cards, modes,
        or rules actually changed.
        """
        found = self._display_for_entry(library_document, entry.entry_id)
        if found is None:
            self.unload_dynamics(entry.entry_id)
            return
        display_id, _display = found
        signature = self._dynamics_signature(library_document, display_id)
        existing = self._dynamics.get(entry.entry_id)
        revision = library_document.get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool):
            revision = 0
        if (
            existing is not None
            and self._dynamics_signatures.get(entry.entry_id) == signature
        ):
            # Re-send the current active modes to the freshly bootstrapped
            # panel without losing suppression or transient activations.
            existing.resend(revision)
            return

        previous_active = existing.active_modes() if existing is not None else {}
        previous_snapshot = existing.snapshot() if existing is not None else None
        self.unload_dynamics(entry.entry_id)
        screens = library.display_screens(library_document, display_id)
        controller = dynamics.DynamicsController(
            self.hass,
            entry.entry_id,
            screens,
            revision,
            functools.partial(self._send_presentation, entry.entry_id),
            display_id=display_id,
        )
        self._dynamics[entry.entry_id] = controller
        self._dynamics_signatures[entry.entry_id] = signature
        controller.start(previous_snapshot)

        # A mode removed or changed while it was active must be reset on the
        # panel, otherwise the last animated rects can stay on the glass.
        current = controller.active_modes()
        stale = {
            screen_id: {
                "mode": "default",
                "transition_ms": const.DEFAULT_MODE_TRANSITION_MS,
                "cards": [],
            }
            for screen_id in previous_active
            if screen_id not in current
        }
        if stale:
            self._send_presentation(
                entry.entry_id,
                {
                    "type": const.TYPE_PRESENTATION,
                    "revision": revision,
                    "presentations": stale,
                },
            )

    def unload_dynamics(self, entry_id: str) -> None:
        """Stop a panel's dynamics runtime and forget its active modes."""
        self._dynamics_signatures.pop(entry_id, None)
        controller = self._dynamics.pop(entry_id, None)
        if controller is not None:
            controller.stop()

    def _send_presentation(self, entry_id: str, payload: dict[str, Any]) -> None:
        """Send a presentation to whichever session is live for the entry."""
        session = self.session_for_entry(entry_id)
        if session is not None and self._registry_matches(session):
            session.connection.send_message(payload)

    def dynamics_state(self) -> dict[str, dict[str, str]]:
        """The active mode per screen for every running dynamics runtime."""
        return {
            entry_id: controller.active_modes()
            for entry_id, controller in self._dynamics.items()
        }

    async def async_test_mode(
        self,
        entry: ConfigEntry,
        screen: str,
        mode: str,
        hold: int = 0,
    ) -> dict[str, Any]:
        """Preview a mode on a live panel through a synthetic manual rule."""
        if self.session_for_entry(entry.entry_id) is None:
            raise layout.LayoutError("The panel is not connected")

        library_document = await self._async_ensure_library()
        found = self._display_for_entry(library_document, entry.entry_id)
        if found is None:
            raise layout.LayoutError("The panel has no assigned display")
        display_id, _display = found
        screens = library.display_screens(library_document, display_id)
        screen_object = screens.get(screen)
        if not isinstance(screen_object, dict):
            raise layout.LayoutError(
                f"Screen {screen!r} is not reachable on this display"
            )
        modes = screen_object.get("modes")
        if not isinstance(modes, dict) or mode not in modes:
            raise layout.LayoutError(f"Screen {screen!r} has no mode {mode!r}")

        controller = self._dynamics.get(entry.entry_id)
        if controller is None:
            self._configure_dynamics(entry, library_document)
            controller = self._dynamics.get(entry.entry_id)
        if controller is None:
            raise layout.LayoutError("The panel has no dynamics runtime")

        pushed = controller.activate_test(screen, mode, hold)
        return {"pushed": pushed, "screen": screen, "mode": mode}

    def handle_dynamics_dismiss(
        self,
        entry: ConfigEntry,
        screen: str,
        mode: str,
    ) -> bool:
        """Dismiss a dismissible rule the panel is showing."""
        controller = self._dynamics.get(entry.entry_id)
        if controller is None:
            return False
        return controller.dismiss(screen, mode)

    async def _poll_services(self, entry: ConfigEntry) -> None:
        """Fetch both service snapshots and push them to a live panel."""
        if self.session_for_entry(entry.entry_id) is None:
            self.unload_services(entry.entry_id)
            return
        lock = self._service_locks.setdefault(entry.entry_id, asyncio.Lock())
        if lock.locked():
            return
        async with lock:
            notifications_url, timers_url = self._service_config(entry)
            notifications, timers = await asyncio.gather(
                demo_services.fetch_notifications(self.hass, notifications_url),
                demo_services.fetch_timers(self.hass, timers_url),
            )
            session = self.session_for_entry(entry.entry_id)
            if session is None:
                self.unload_services(entry.entry_id)
                return
            if notifications is not None or timers is not None:
                _LOGGER.debug(
                    "Demo services snapshot for %s: %s notifications, %s timers",
                    entry.entry_id,
                    len(notifications) if notifications is not None else "no",
                    len(timers) if timers is not None else "no",
                )
            if notifications is not None:
                previous = self._service_last_notifications.get(entry.entry_id)
                if previous != notifications:
                    self._service_last_notifications[entry.entry_id] = notifications
                    session.connection.send_message(
                        {
                            "type": const.TYPE_NOTIFICATIONS,
                            "notifications": notifications,
                        }
                    )
            if timers is not None:
                session.connection.send_message(
                    {"type": const.TYPE_TIMERS, "timers": timers}
                )

    async def handle_notification_action(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Dismiss one notification or clear them all in the demo service."""
        session = self.session_for_connection(connection)
        if session is None:
            connection.send_error(
                msg["id"],
                const.ERR_PROTOCOL_ORDER,
                "The panel must send hello before a notification action",
            )
            return
        notifications_url, _ = self._service_config(session.entry)
        if msg["action"] == "clear":
            delivered = await demo_services.clear_notifications(hass, notifications_url)
        else:
            notification_id = msg.get("notification_id")
            if not notification_id:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    "dismiss requires an id",
                )
                return
            delivered = await demo_services.dismiss_notification(
                hass, notifications_url, notification_id
            )
        if not delivered:
            # The panel removed the row optimistically; force the next poll
            # to resend the authoritative list.
            self._service_last_notifications.pop(session.entry.entry_id, None)
            connection.send_error(
                msg["id"],
                const.ERR_SERVICE_UNAVAILABLE,
                "The notification service did not answer",
            )
            return
        connection.send_result(msg["id"])
        self.hass.async_create_task(
            self._poll_services(session.entry),
            "refresh habi panel notifications",
        )

    async def handle_timer_action(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Start, cancel, or clear timers in the demo service."""
        session = self.session_for_connection(connection)
        if session is None:
            connection.send_error(
                msg["id"],
                const.ERR_PROTOCOL_ORDER,
                "The panel must send hello before a timer action",
            )
            return
        _, timers_url = self._service_config(session.entry)
        action = msg["action"]
        if action == "start":
            seconds = msg.get("seconds")
            if not isinstance(seconds, int) or isinstance(seconds, bool):
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    "start requires seconds",
                )
                return
            delivered = await demo_services.start_timer(
                hass,
                timers_url,
                name=msg.get("name") or "Timer",
                seconds=seconds,
            )
        elif action == "clear":
            delivered = await demo_services.clear_timers(hass, timers_url)
        else:
            timer_id = msg.get("timer_id")
            if not timer_id:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    "cancel requires an id",
                )
                return
            delivered = await demo_services.cancel_timer(hass, timers_url, timer_id)
        if not delivered:
            connection.send_error(
                msg["id"],
                const.ERR_SERVICE_UNAVAILABLE,
                "The time service did not answer",
            )
            return
        connection.send_result(msg["id"])
        self.hass.async_create_task(
            self._poll_services(session.entry),
            "refresh habi panel timers",
        )

    def _send_cards(self, entry: ConfigEntry, payload: list[dict[str, Any]]) -> bool:
        """Push card values to a live panel."""
        session = self.session_for_entry(entry.entry_id)
        if session is None or not payload:
            return False
        session.connection.send_message({"type": const.TYPE_CARDS, "cards": payload})
        return True

    def _send_card_snapshot(self, entry: ConfigEntry) -> bool:
        configs = list(self._card_configs.get(entry.entry_id, {}).values())
        if not configs:
            return False
        return self._send_cards(
            entry,
            state.cards_payload(self.hass, entry, configs),
        )

    # -- media artwork ---------------------------------------------------

    def _schedule_media_artwork(self, entry: ConfigEntry) -> None:
        """Fetch artwork for every media card on this panel."""
        for card in self._card_configs.get(entry.entry_id, {}).values():
            if card.component == "media_card" and card.entity:
                self._schedule_artwork(entry, card.id, card.entity)

    @callback
    def _schedule_artwork(
        self,
        entry: ConfigEntry,
        card_id: str,
        entity_id: str,
    ) -> None:
        """Fetch one card's artwork when its identity changed.

        The candidate identity is computed from the entity's ``State``
        before any task is touched, so progress/position updates cost only
        a hash: they neither fetch nor re-encode, and they do not cancel a
        fetch that is already retrieving the same image. Only a genuinely
        new identity replaces an in-flight task.
        """
        key = (entry.entry_id, card_id)
        identity = media.identity_from_state(self.hass.states.get(entity_id))
        if identity is None or self._artwork.get(key) == identity:
            return

        previous = self._artwork_tasks.get(key)
        if previous is not None and not previous.done():
            if self._artwork_pending.get(key) == identity:
                # Same image already on its way: leave it alone.
                return
            previous.cancel()

        self._artwork_pending[key] = identity
        task = self.hass.async_create_task(
            self._async_send_artwork(entry, card_id, entity_id, identity),
            f"habi_panel artwork {entry.entry_id} {card_id}",
            eager_start=False,
        )
        self._artwork_tasks[key] = task
        task.add_done_callback(functools.partial(self._artwork_done, key))

    @callback
    def _artwork_done(
        self,
        key: tuple[str, str],
        task: asyncio.Task[None],
    ) -> None:
        """Forget a finished task, but only if it is still the current one."""
        if self._artwork_tasks.get(key) is task:
            self._artwork_tasks.pop(key, None)
            self._artwork_pending.pop(key, None)

    async def _async_send_artwork(
        self,
        entry: ConfigEntry,
        card_id: str,
        entity_id: str,
        identity: str,
    ) -> None:
        """Fetch and push the artwork for the candidate identity."""
        key = (entry.entry_id, card_id)
        try:
            artwork = await media.async_get_artwork(
                self.hass,
                entity_id,
                identity=identity,
            )
            if artwork is None or self._artwork.get(key) == artwork.key:
                return
            session = self.session_for_entry(entry.entry_id)
            if session is None:
                return
            self._send_media_frames(session, card_id, artwork)
            self._artwork[key] = artwork.key
        except Exception:  # never surface card art as a task error
            _LOGGER.debug("Artwork delivery failed for %s", entry.entry_id)

    def _send_media_frames(
        self,
        session: PanelSession,
        card_id: str,
        artwork: media.Artwork,
    ) -> None:
        """Stream one artwork image as sequential, base64-encoded chunks."""
        key = (session.entry.entry_id, card_id)
        stream = self._artwork_streams.get(key, 0)
        chunks = media.split_chunks(artwork.data)
        for seq, chunk in enumerate(chunks):
            session.connection.send_message(
                {
                    "type": const.TYPE_MEDIA,
                    "card": card_id,
                    "stream": stream,
                    "seq": seq,
                    "last": seq == len(chunks) - 1,
                    "mime": artwork.mime,
                    "data": base64.b64encode(chunk).decode("ascii"),
                }
            )
        self._artwork_streams[key] = stream + 1

    def _unload_artwork(self, entry_id: str) -> None:
        """Stop artwork fetches and forget sent identities for a panel.

        The cache is cleared on every card (re)configuration and on
        unload, so a freshly connected panel always receives its art.
        """
        for key, task in list(self._artwork_tasks.items()):
            if key[0] == entry_id:
                task.cancel()
                self._artwork_tasks.pop(key, None)
        for cache in (self._artwork, self._artwork_streams, self._artwork_pending):
            for key in [key for key in cache if key[0] == entry_id]:
                cache.pop(key, None)

    @callback
    def _tick_media_cards(
        self,
        entry: ConfigEntry,
        _now: dt.datetime | None = None,
    ) -> None:
        """Push live progress for media cards that are currently playing."""
        session = self.session_for_entry(entry.entry_id)
        if session is None:
            return
        playing: list[cards.CardConfig] = []
        for card in self._card_configs.get(entry.entry_id, {}).values():
            if card.component != "media_card" or card.entity is None:
                continue
            media_state = self.hass.states.get(card.entity)
            if media_state is not None and media_state.state == "playing":
                playing.append(card)
        if playing:
            self._send_cards(
                session.entry,
                state.cards_payload(self.hass, session.entry, playing),
            )

    @callback
    def _handle_card_entity_change(self, entry_id: str, event: Any) -> None:
        """One mapped entity changed: push the affected cards."""
        session = self.session_for_entry(entry_id)
        if session is None:
            return
        entity_id = event.data.get("entity_id")
        configs = [
            card
            for card in self._card_configs.get(entry_id, {}).values()
            if card.entity == entity_id or card.popup_entity == entity_id
        ]
        if not configs:
            return
        self._send_cards(
            session.entry,
            state.cards_payload(self.hass, session.entry, configs),
        )
        for card in configs:
            if card.component == "media_card" and card.entity == entity_id:
                self._schedule_artwork(session.entry, card.id, entity_id)

    async def handle_card_action(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Operate the entity configured for a card, after checking the layout."""
        session = self.session_for_connection(connection)
        if session is None:
            connection.send_error(
                msg["id"],
                const.ERR_PROTOCOL_ORDER,
                "The panel must send hello before an action",
            )
            return

        card_id = msg["card"]
        action = msg["action"]
        card = self._card_configs.get(session.entry.entry_id, {}).get(card_id)
        if card is None:
            document = await self.layout_store.async_load(session.entry.entry_id)
            card = cards.cards_by_id(document).get(card_id)
        if card is None:
            connection.send_error(
                msg["id"],
                const.ERR_UNKNOWN_CARD,
                f"Unknown card {card_id!r}",
            )
            return
        control_entity = card.control_entity
        control_domain = (
            control_entity.split(".", 1)[0] if control_entity is not None else None
        )

        # Media transport buttons are direct card controls: they do not
        # replace (or have to match) the card's configured tap action.
        media_service = cards.media_service(action)
        if media_service is not None:
            if card.component != "media_card" or card.entity_domain != "media_player":
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    f"Card {card_id!r} is not a media player card",
                )
                return
            try:
                await hass.services.async_call(
                    "media_player",
                    media_service,
                    {"entity_id": card.entity},
                    blocking=True,
                )
            except HomeAssistantError as err:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_NOT_ALLOWED,
                    str(err),
                )
                return
            connection.send_result(msg["id"])
            return

        if action == "set_temperature":
            if card.action != "popup" or card.popup != "heating":
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    f"Card {card_id!r} does not open a temperature popup",
                )
                return
            if control_entity is None or control_domain != "climate":
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    f"Card {card_id!r} has no climate entity",
                )
                return
            value = msg.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    "set_temperature requires a numeric value",
                )
                return
            try:
                await hass.services.async_call(
                    "climate",
                    "set_temperature",
                    {"entity_id": control_entity, "temperature": float(value)},
                    blocking=True,
                )
            except HomeAssistantError as err:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_NOT_ALLOWED,
                    str(err),
                )
                return
            connection.send_result(msg["id"])
            return

        if card.action == "popup":
            if action not in {"turn_on", "turn_off"}:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    f"Card {card_id!r} only accepts temperature or power changes",
                )
                return
            if control_entity is None:
                connection.send_error(
                    msg["id"],
                    websocket_api.const.ERR_INVALID_FORMAT,
                    f"Card {card_id!r} has no control entity",
                )
                return
        elif action != card.action:
            connection.send_error(
                msg["id"],
                websocket_api.const.ERR_INVALID_FORMAT,
                f"Card {card_id!r} is configured for {card.action!r}",
            )
            return
        service = cards.action_service(action)
        entity = control_entity if card.action == "popup" else card.entity
        if service is None or entity is None:
            connection.send_error(
                msg["id"],
                websocket_api.const.ERR_INVALID_FORMAT,
                f"Card {card_id!r} has no service action",
            )
            return
        try:
            await hass.services.async_call(
                "homeassistant",
                service,
                {"entity_id": entity},
                blocking=True,
            )
        except HomeAssistantError as err:
            connection.send_error(
                msg["id"],
                websocket_api.const.ERR_NOT_ALLOWED,
                str(err),
            )
            return
        connection.send_result(msg["id"])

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
                capabilities=msg.get("capabilities") or {},
            )
            self._sessions[entry.entry_id] = session
            connection.subscriptions["habi_panel"] = functools.partial(
                self._on_connection_closed, entry.entry_id, connection
            )
        else:
            session = current
            if "capabilities" in msg:
                session.capabilities = msg["capabilities"] or {}

        if msg.get("registry_version") is not None:
            session.registry_version = msg["registry_version"]

        self._ensure_relay_states(entry)
        advertised = session.capabilities.get(const.CAP_RELAYS)
        if advertised is not None and advertised != self.relay_count(entry):
            _LOGGER.warning(
                "Panel %s advertises %s relays but its entry has %s; "
                "re-pair the panel to recreate its entities",
                entry.entry_id,
                advertised,
                self.relay_count(entry),
            )
        connection.send_result(msg["id"], {"ha_version": HA_VERSION})
        # Entities become available now; the panel follows up with its
        # authoritative relay_state report. The layout (if HA has one)
        # follows in the same post-hello window.
        async_dispatcher_send(self.hass, relay_signal(entry.entry_id))
        bootstrapped = await self._async_send_bootstrap(entry, session)
        document = await self.layout_store.async_load(entry.entry_id)
        if bootstrapped:
            self.configure_cards(entry, document)
        else:
            self.unload_cards(entry.entry_id)
        self.configure_header(entry, document)
        self.configure_services(entry)
        if bootstrapped and not await self.layout_store.async_is_reset(entry.entry_id):
            library_document = await self._async_ensure_library()
            self._configure_dynamics(entry, library_document)
        else:
            self.unload_dynamics(entry.entry_id)
        self._notify_layout_updated(entry.entry_id)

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
            "registry_version",
            "health",
            "last_validation_error",
        ):
            if field_name in msg:
                setattr(session.status, field_name, msg[field_name])
        if msg.get("registry_version") is not None:
            session.registry_version = msg["registry_version"]
        connection.send_result(msg["id"])
        self._notify_layout_updated(session.entry.entry_id)

    async def handle_relay_state(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        """Accept the panel's authoritative relay state report."""
        session = self.session_for_connection(connection)
        if session is None:
            connection.send_error(
                msg["id"],
                const.ERR_PROTOCOL_ORDER,
                "The panel must send hello before relay_state",
            )
            return

        expected = self.relay_count(session.entry)
        states = msg["relays"]
        if len(states) != expected:
            connection.send_error(
                msg["id"],
                const.ERR_RELAY_COUNT_MISMATCH,
                f"Expected {expected} relay states, got {len(states)}",
            )
            return

        self._relay_states[session.entry.entry_id] = list(states)
        connection.send_result(msg["id"])
        async_dispatcher_send(self.hass, relay_signal(session.entry.entry_id))

    def _on_connection_closed(
        self,
        entry_id: str,
        connection: websocket_api.ActiveConnection,
    ) -> None:
        """Drop a closing connection without affecting its replacement."""
        session = self._sessions.get(entry_id)
        if session is not None and session.connection is connection:
            self._sessions.pop(entry_id, None)
            self.unload_cards(entry_id)
            self.unload_header(entry_id)
            self.unload_services(entry_id)
            # Keep the dynamics runtime: rule state (dismissals, timed
            # activations) must survive a reconnect. Its send callback is a
            # no-op while no session is live, and hello re-sends the snapshot.
            # Entities go unavailable; they keep their last known state.
            async_dispatcher_send(self.hass, relay_signal(entry_id))
            self._notify_layout_updated(entry_id)

    def drop_entry(self, entry: ConfigEntry) -> None:
        """Forget a live session while unloading its config entry."""
        self._sessions.pop(entry.entry_id, None)
        self._relay_states.pop(entry.entry_id, None)
        self._layout_locks.pop(entry.entry_id, None)
        self.unload_cards(entry.entry_id)
        self.unload_header(entry.entry_id)
        self.unload_services(entry.entry_id)
        self.unload_dynamics(entry.entry_id)
