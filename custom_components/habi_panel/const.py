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
TYPE_BOOTSTRAP: Final = "habi_panel/bootstrap"  # phase 3
TYPE_STATE: Final = "habi_panel/state"  # phase 2
TYPE_COMMAND: Final = "habi_panel/command"  # phase 2
TYPE_COMMAND_RESPONSE: Final = "habi_panel/command_response"  # phase 2
TYPE_MEDIA: Final = "habi_panel/media"  # later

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
# code lifecycle; we only translate these into flow errors).
PANEL_ERR_INVALID_CODE: Final = "invalid_code"
PANEL_ERR_CODE_EXPIRED: Final = "code_expired"
PANEL_ERR_CODE_USED: Final = "code_used"
PANEL_ERR_NOT_PAIRING: Final = "not_pairing"
PANEL_ERR_INVALID_PIN: Final = "invalid_pin"
PANEL_ERR_CHALLENGE_EXPIRED: Final = "challenge_expired"
PANEL_ERR_TOO_MANY_ATTEMPTS: Final = "too_many_attempts"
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
