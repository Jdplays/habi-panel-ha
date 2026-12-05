"""Constants for the Habi Panel integration.

Everything in this module is part of the shared contract with the panel
firmware (sibling repo ``habi-panel``, ``docs/panel-firmware.md``) or with
Home Assistant core. Changing a value here changes the wire protocol or
the persisted data layout — treat it as a breaking change.

Design: ``docs/ha-integration.md`` in this repo.
"""

from typing import Final

DOMAIN: Final = "habi_panel"

# ---------------------------------------------------------------------------
# Config entry data keys.
#
# Only non-sensitive identifiers live here. The access token and the
# refresh-token secret never appear in the config entry; the token pair
# lives in HA's auth store (`.storage/auth`) and is addressed by id.
# ---------------------------------------------------------------------------

CONF_DEVICE_ID: Final = "device_id"  # the panel's UUID (also the unique_id)
CONF_NAME: Final = "name"  # friendly name chosen at pairing
CONF_PANEL_URL: Final = "panel_url"  # where we reach the panel (pairing only)
CONF_HA_URL: Final = "ha_url"  # where the panel should connect to us
CONF_USER_ID: Final = "user_id"  # the system user the panel authenticates as
CONF_REFRESH_TOKEN_ID: Final = "refresh_token_id"  # for revocation
CONF_DISCOVERY_HOST: Final = "host"
CONF_DISCOVERY_PORT: Final = "port"

# Optional per-panel URLs for the standalone demo services. They are
# stored in the config entry's options so changing them does not touch
# the pairing. Defaults assume the services run beside Home Assistant.
CONF_NOTIFICATION_URL: Final = "notification_url"
CONF_TIME_URL: Final = "time_url"
DEFAULT_NOTIFICATION_URL: Final = "http://127.0.0.1:8099"
DEFAULT_TIME_URL: Final = "http://127.0.0.1:8100"

# Capabilities the panel advertises about itself. They are learned during
# pairing (so entities exist before the first session) and repeated in
# ``hello`` (so a live session can be checked against the stored entry).
# The shape is a JSON object; today it carries one key:
#
#   {"relays": 2}
#
# Panels are fixed hardware: the capability document is the source of
# truth for how many relay entities Home Assistant creates.
CONF_CAPABILITIES: Final = "capabilities"
CAP_RELAYS: Final = "relays"
DEFAULT_RELAY_COUNT: Final = 2
MAX_RELAYS: Final = 16

# ---------------------------------------------------------------------------
# Layout document contract (phase 3).
#
# The canonical format is in docs/ha-integration.md. These caps are
# enforced by the integration on save and by the panel on apply; both
# sides must agree, so change them only in lockstep with the firmware.
# ---------------------------------------------------------------------------

LAYOUT_SCHEMA_VERSION: Final = 1
MAX_LAYOUT_SCREENS: Final = 8
MAX_LAYOUT_INSTANCES: Final = 24
MAX_LAYOUT_BYTES: Final = 16 * 1024
PANEL_WIDTH: Final = 720
PANEL_HEIGHT: Final = 720
LAYOUT_STORAGE_VERSION: Final = 1

# The screen library may hold more screens than one panel document; each
# display selects a reachable set capped at MAX_LAYOUT_SCREENS.
MAX_LIBRARY_SCREENS: Final = 64
LIBRARY_SCHEMA_VERSION: Final = 3
LIBRARY_STORAGE_VERSION: Final = 1

# Dynamic screen modes and rules (library schema 3). These are authored in
# the shared library and evaluated by Home Assistant; they never travel to
# the panel inside the layout document. A mode is a named set of overrides
# for one screen's cards; a rule selects a mode from a trigger.
MAX_SCREEN_MODES: Final = 8
MAX_SCREEN_RULES: Final = 32
MAX_MODE_ID: Final = 24
MAX_RULE_ID: Final = 32
MIN_MODE_TRANSITION_MS: Final = 100
MAX_MODE_TRANSITION_MS: Final = 2000
DEFAULT_MODE_TRANSITION_MS: Final = 400
MAX_RULE_PRIORITY: Final = 100
MAX_RULE_HOLD: Final = 86400
MAX_RULE_FOR: Final = 3600
MAX_TRIGGER_STATES: Final = 8
MAX_RULE_DISPLAYS: Final = 32
MAX_EVENT_TYPE: Final = 64
WEEKDAYS: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Screen scopes in the shared library.
SCREEN_SCOPE_GLOBAL: Final = "global"
SCREEN_SCOPE_LOCAL: Final = "local"

# Built-in relay selection: a library-only card field resolved to the
# assigned panel's switch entity when a document is assembled.
MAX_BUILTIN_RELAYS: Final = 2

# Logical display ids are slugged, URL-safe strings; names are human text.
MAX_DISPLAY_ID: Final = 32
MAX_DISPLAY_NAME: Final = 48

# Auto-return to the display's home screen after this many seconds of
# inactivity. 0 disables it; the panel and editor share these bounds.
DEFAULT_RETURN_AFTER: Final = 30
MAX_RETURN_AFTER: Final = 3600
MAX_CARD_ID: Final = 32
MAX_CARD_TEXT: Final = 48
MAX_ENTITY_ID: Final = 128
MAX_CHROME_TABS: Final = 4
MAX_CHROME_TAB_LABEL: Final = 24
MAX_CHROME_ICON: Final = 24
CHROME_HEADER_WIDGETS: Final = (
    "title",
    "clock",
    "inside",
    "weather",
    "back",
    "panel",
    "notifications",
    "timers",
)

# Services and the admin WebSocket surface that edit layouts. The panel
# session commands above stay system-user-only; these are for Home
# Assistant users (the future editor page).
SERVICE_SAVE_LAYOUT: Final = "save_layout"
SERVICE_GET_LAYOUT: Final = "get_layout"
SERVICE_RESET_LAYOUT: Final = "reset_layout"

# Admin WebSocket commands for the editor page (not the panel session).
WS_TYPE_LAYOUT_GET: Final = "habi_panel/layout/get"
WS_TYPE_LAYOUT_SAVE: Final = "habi_panel/layout/save"
WS_TYPE_LAYOUT_RESET: Final = "habi_panel/layout/reset"
WS_TYPE_LAYOUT_PANELS: Final = "habi_panel/layout/panels"
WS_TYPE_REGISTRY_GET: Final = "habi_panel/registry/get"
WS_TYPE_LIBRARY_GET: Final = "habi_panel/library/get"
WS_TYPE_LIBRARY_SAVE: Final = "habi_panel/library/save"
WS_TYPE_LIBRARY_RESET: Final = "habi_panel/library/reset"
WS_TYPE_LIBRARY_TAILOR: Final = "habi_panel/library/tailor"
WS_TYPE_LIBRARY_PROMOTE: Final = "habi_panel/library/promote"
WS_TYPE_LIBRARY_RESTORE: Final = "habi_panel/library/restore"
WS_TYPE_LIBRARY_DUPLICATE: Final = "habi_panel/library/duplicate"
WS_TYPE_LIBRARY_DELETE_SCREEN: Final = "habi_panel/library/delete_screen"
WS_TYPE_DYNAMICS_GET: Final = "habi_panel/dynamics/get"
WS_TYPE_DYNAMICS_TEST: Final = "habi_panel/dynamics/test"

# Event fired on the HA bus whenever a panel's layout status changes
# (connect, disconnect, status report, save, reset). The editor page
# subscribes so its applied-revision indicator stays current.
EVENT_LAYOUT_UPDATED: Final = f"{DOMAIN}_layout_updated"

# Event fired when the shared screen library is saved or reset. The editor
# subscribes to refresh the shared screens and display assignments.
EVENT_LIBRARY_UPDATED: Final = f"{DOMAIN}_library_updated"

# The editor is a custom frontend panel (``panel_custom``). Its module
# and assets are served from the integration's ``static/`` directory.
EDITOR_STATIC_URL: Final = "/habi_panel_static"
EDITOR_MODULE: Final = "habi-panel-editor.js"
EDITOR_ELEMENT: Final = "habi-panel-editor"
EDITOR_PANEL_URL_PATH: Final = "habi-panel-layout"

# ---------------------------------------------------------------------------
# Session protocol message types.
#
# The session runs on HA's WebSocket API (`/api/websocket`). The panel
# authenticates with the protocol-level `auth` handshake using its
# long-lived access token, then speaks these custom commands. Every
# panel->HA message carries an increasing integer `id` (required by the
# WS API dispatcher); HA->panel replies reference that id. Replies use
# one envelope (HA 2026.10): `{"type": "result", "success": true|false,
# "result"/"error": ...}` — see docs/ha-integration.md -> "The wire".
# ---------------------------------------------------------------------------

TYPE_HELLO: Final = "habi_panel/hello"
TYPE_STATUS: Final = "habi_panel/status"
TYPE_UNPAIR: Final = "habi_panel/unpair"
TYPE_BOOTSTRAP: Final = "habi_panel/bootstrap"
TYPE_STATE: Final = "habi_panel/state"  # HA -> panel relay delta
TYPE_CARDS: Final = "habi_panel/cards"  # HA -> panel card values
TYPE_HEADER: Final = "habi_panel/header"  # HA -> panel clock/weather/temps
TYPE_NOTIFICATIONS: Final = "habi_panel/notifications"  # HA -> panel list
TYPE_TIMERS: Final = "habi_panel/timers"  # HA -> panel list
TYPE_NOTIFICATION_ACTION: Final = "habi_panel/notification_action"  # panel -> HA
TYPE_TIMER_ACTION: Final = "habi_panel/timer_action"  # panel -> HA
TYPE_ACTION: Final = "habi_panel/action"  # panel -> HA simple action
TYPE_RELAY_STATE: Final = "habi_panel/relay_state"  # panel -> HA report
TYPE_PRESENTATION: Final = "habi_panel/presentation"  # HA -> panel modes
TYPE_DISMISS: Final = "habi_panel/dismiss"  # panel -> HA dismiss a rule
TYPE_MEDIA: Final = "habi_panel/media"  # HA -> panel artwork chunks

# Media artwork is JPEG, resized to fit within a 320x320 square and sent
# in raw chunks no larger than 6 KiB (before base64). The panel and the
# integration must agree on these caps.
MEDIA_CHUNK_BYTES: Final = 6144
MEDIA_IMAGE_MAX: Final = 320
MEDIA_MIME: Final = "image/jpeg"

# ---------------------------------------------------------------------------
# Error codes for our commands (the panel keys its behaviour off these).
# Standard WS API codes (unauthorized, invalid_format, ...) come from
# homeassistant.components.websocket_api.const.
# ---------------------------------------------------------------------------

# The token's user does not match the device id the panel declared in
# `hello`. The session is rejected and the token is revoked; the panel
# drops back to onboarding.
ERR_IDENTITY_MISMATCH: Final = "identity_mismatch"

# A message arrived out of protocol order (e.g. `status` before `hello`).
ERR_PROTOCOL_ORDER: Final = "protocol_order"

# A panel may report a different relay count than its pairing entry
# advertised (firmware changed); the report is rejected rather than
# silently reshaping entities.
ERR_RELAY_COUNT_MISMATCH: Final = "relay_count_mismatch"

# The panel's compiled component set differs from the vendored registry;
# a layout authored here cannot be validated for it, so nothing is pushed.
ERR_REGISTRY_MISMATCH: Final = "registry_mismatch"

# An action named a card id that is not in the stored document.
ERR_UNKNOWN_CARD: Final = "unknown_card"

# A notification/timer action could not be delivered to its demo service.
ERR_SERVICE_UNAVAILABLE: Final = "service_unavailable"

# ---------------------------------------------------------------------------
# Pairing.
#
# The panel runs a small HTTP listener only while it is in onboarding.
# The PIN shown on the panel's screen guards a short-lived challenge
# (5-minute TTL) and is rate-limited (five wrong attempts lock the
# challenge); the token we hand it is long-lived. Three calls, all
# inside the onboarding window:
#
#   1. POST /pair/start   {}                          -> {"challenge_id": ...}
#   2. POST /pair/confirm {"challenge_id": ..., "pin": ...}
#                                         -> {"device_id": ..., "name": ...}
#   3. POST /pair/token   {"device_id": ..., "token": ..., "ha_url": ...,
#                          "instance_name": ...}      -> {"ok": true}
#
# Three calls because the PIN must be confirmed before the token is
# minted (we learn the device id in call 2), and the minted token is
# delivered in call 3.
# ---------------------------------------------------------------------------

PAIR_START_ENDPOINT: Final = "/pair/start"
PAIR_CONFIRM_ENDPOINT: Final = "/pair/confirm"
PAIR_TOKEN_ENDPOINT: Final = "/pair/token"

# Error strings returned by the panel's pairing listener (it owns the
# challenge lifecycle; we only translate these into flow errors).
PANEL_ERR_ALREADY_PAIRED: Final = "already_paired"
PANEL_ERR_NOT_PAIRING: Final = "not_pairing"
PANEL_ERR_INVALID_PIN: Final = "invalid_pin"
PANEL_ERR_CHALLENGE_EXPIRED: Final = "challenge_expired"
PANEL_ERR_TOO_MANY_ATTEMPTS: Final = "too_many_attempts"
PANEL_ERR_STORAGE_FAILED: Final = "storage_failed"
PANEL_SERVICE_TYPE: Final = "_habi-panel._tcp.local."

# ---------------------------------------------------------------------------
# Token issuance.
#
# The panel's identity is a *system user* in HA's auth store. A system
# user may only hold system-type refresh tokens (HA enforces this, and
# system users cannot be bound to an OAuth client), so the minted
# refresh token is system type. That is exactly what we want: system
# tokens never expire, and the access-token JWT issued from them can
# carry a multi-year lifetime. That JWT is the design's "long-lived
# access token dedicated to that device id": the panel stores one
# opaque string and presents it in the WS `auth` handshake, which HA
# validates directly. (The WS auth phase accepts any valid token; it is
# the `only_system_user` gate on the session commands that keeps the
# session panel-only.)
# ---------------------------------------------------------------------------

ACCESS_TOKEN_TTL_DAYS: Final = 3650  # 10 years; effectively permanent
