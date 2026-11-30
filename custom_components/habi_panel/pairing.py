"""One-time pairing dialogue with a panel.

The panel's onboarding screen shows a short-lived, single-use PIN. When
the admin enters it in the config flow, this module plays the HA side of
the pairing dance:

    1. ``async_start_pairing`` / ``async_confirm_pin``
                                  start and confirm the PIN challenge
                                  over the panel's one-time HTTP
                                  listener; learn its device id.
    2. ``async_create_panel_credentials``
                                  mint the panel's identity in HA's auth
                                  store: a system user + a system-type
                                  refresh token, and a 10-year
                                  access-token JWT to hand over.
    3. ``async_deliver_token``   hand the token (and the HA URL to
                                  connect to) to the panel over its
                                  pairing listener.

Afterwards the config entry is created; the only unauthenticated
surface in the whole system is that short-lived listener
(``docs/ha-integration.md`` -> "Per-panel identity and pairing").

Credentials are revoked by ``async_revoke_credentials`` when the pairing
is deleted (or when the panel proves it is not the device the entry
expects).

The exact request/response shapes are the shared contract with the
firmware repo (``docs/panel-firmware.md``); the endpoint paths and
error strings live in ``const.py``.
"""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import aiohttp
import homeassistant.auth.models as auth_models
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import const

# Pairing happens on the LAN; a slow/unresponsive panel must not wedge
# the config flow.
_PAIRING_TIMEOUT = aiohttp.ClientTimeout(total=5.0)


class PairingError(Exception):
    """Base class for pairing failures.

    Subclasses map 1:1 onto config-flow error keys, so the flow can
    surface a specific error to the user without string matching.
    """


class PanelUnreachable(PairingError):
    """The panel's HTTP endpoint could not be reached at all."""


class AlreadyPaired(PairingError):
    """The panel is already paired and refuses to start a challenge."""


class PinInvalid(PairingError):
    """The panel rejected the displayed PIN."""


class ChallengeExpired(PairingError):
    """The physical-access challenge expired."""


class TooManyAttempts(PairingError):
    """The panel locked the challenge after repeated incorrect PINs."""


class TokenDeliveryFailed(PairingError):
    """The panel refused the token (it left onboarding).

    Distinct from the PIN errors: the panel must be re-opened and
    re-paired, not just given a new PIN.
    """


class PanelStorageFailed(PairingError):
    """The panel could not persist the credentials it was handed."""


_PAIRING_ERRORS: dict[str, type[PairingError]] = {
    const.PANEL_ERR_ALREADY_PAIRED: AlreadyPaired,
    const.PANEL_ERR_INVALID_PIN: PinInvalid,
    const.PANEL_ERR_CHALLENGE_EXPIRED: ChallengeExpired,
    const.PANEL_ERR_TOO_MANY_ATTEMPTS: TooManyAttempts,
    const.PANEL_ERR_STORAGE_FAILED: PanelStorageFailed,
}


def _is_success(status: int) -> bool:
    """HTTP 2xx."""
    return 200 <= status < 300


async def _post(
    hass: HomeAssistant, panel_url: str, endpoint: str, payload: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    """POST JSON to the panel; return ``(status, object body)``.

    Uses Home Assistant's shared aiohttp session (no extra dependency)
    and translates transport failures into :class:`PanelUnreachable`.
    """
    session = async_get_clientsession(hass)
    url = f"{panel_url.rstrip('/')}{endpoint}"
    try:
        async with session.post(
            url, json=payload, timeout=_PAIRING_TIMEOUT
        ) as response:
            return response.status, await _response_body(response)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise PanelUnreachable from err


async def _response_body(response: aiohttp.ClientResponse) -> dict[str, Any]:
    """Return an object-shaped JSON response, or an empty object."""
    try:
        body = await response.json(content_type=None)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _raise_pairing_error(body: dict[str, Any]) -> None:
    """Raise the error named in a panel error response, if any."""
    error_type = _PAIRING_ERRORS.get(body.get("error"))
    if error_type is not None:
        raise error_type


async def async_start_pairing(hass: HomeAssistant, panel_url: str) -> str:
    """Ask the panel to display a short-lived physical-access PIN."""
    status, body = await _post(hass, panel_url, const.PAIR_START_ENDPOINT, {})
    if _is_success(status):
        challenge_id = body.get("challenge_id")
        if isinstance(challenge_id, str) and challenge_id:
            return challenge_id
        raise PanelUnreachable("Panel did not start a pairing challenge")
    error_type = _PAIRING_ERRORS.get(body.get("error"))
    if error_type is not None:
        raise error_type
    raise PanelUnreachable("Panel returned an unexpected pairing response")


async def async_confirm_pin(
    hass: HomeAssistant, panel_url: str, challenge_id: str, pin: str
) -> tuple[str, str, dict[str, Any]]:
    """Confirm the PIN and return ``(device_id, advertised_name, capabilities)``.

    ``capabilities`` is the panel's capability document (today
    ``{"relays": 2}``). It is stored on the config entry so the relay
    entities can be created before the first session; a panel that
    predates capability advertisement yields an empty object and the
    integration falls back to two relays.
    """
    status, body = await _post(
        hass,
        panel_url,
        const.PAIR_CONFIRM_ENDPOINT,
        {"challenge_id": challenge_id, "pin": pin.replace(" ", "")},
    )
    if _is_success(status):
        device_id = body.get("device_id")
        name = body.get("name")
        capabilities = body.get(const.CONF_CAPABILITIES)
        if isinstance(device_id, str) and device_id:
            return (
                device_id,
                name if isinstance(name, str) and name else "Habi Panel",
                capabilities if isinstance(capabilities, dict) else {},
            )
        raise PanelUnreachable("Panel returned an invalid confirmation response")

    _raise_pairing_error(body)
    raise PanelUnreachable("Panel returned an unexpected pairing response")


async def async_create_panel_credentials(
    hass: HomeAssistant, name: str
) -> tuple[auth_models.User, auth_models.RefreshToken, str]:
    """Create the panel's HA identity; return (user, refresh_token, access_token).

    - User: system-generated (``hass.auth.async_create_system_user``),
      named after the panel (include the device id short form if
      available at the call site — see ``async_pair``). Leave
      ``local_only`` unset: the panel connects from the LAN, not the
      HA host.
    - Refresh token: **system type** — the only type a system user may
      hold (HA rejects the others for system users; pass
      ``token_type=auth_models.TOKEN_TYPE_SYSTEM`` or omit it, which
      defaults to system for system users). Do *not* pass
      ``client_id``: system users cannot be bound to an OAuth client.
      Give it a ``client_name`` derived from the panel name and
      ``access_token_expiration=timedelta(days=const.ACCESS_TOKEN_TTL_DAYS)``.
      System tokens never expire, so the token is permanent until
      revoked.
    - Access token: ``hass.auth.async_create_access_token(refresh_token)``
      (synchronous) — a JWT valid for the lifetime above. This opaque
      string is the "long-lived access token" the panel stores.

    The returned JWT is the long-lived token the panel stores. Revoking
    the refresh token later (re-pair / entry deletion) both kills any
    live session (the WS auth phase registers a revoke callback) and
    makes future ``auth`` handshakes fail.
    """
    user = await hass.auth.async_create_system_user(name)
    try:
        refresh_token = await hass.auth.async_create_refresh_token(
            user,
            client_name=name,
            access_token_expiration=timedelta(days=const.ACCESS_TOKEN_TTL_DAYS),
        )
    except Exception:
        await hass.auth.async_remove_user(user)
        raise

    access_token = hass.auth.async_create_access_token(refresh_token)
    return user, refresh_token, access_token


async def async_deliver_token(
    hass: HomeAssistant,
    panel_url: str,
    device_id: str,
    token: str,
    ha_url: str,
    instance_name: str,
) -> None:
    """Hand the token to the panel over its pairing listener.

    ``POST {panel_url}{const.PAIR_TOKEN_ENDPOINT}`` with
    ``{"device_id", "token", "ha_url", "instance_name"}``.

    The panel verifies the pairing is in progress for that device id
    and stores the token in its encrypted NVS partition. A 4xx with
    body ``{"error": const.PANEL_ERR_NOT_PAIRING}`` means the panel
    left onboarding (e.g. the admin cancelled) — raise
    :class:`TokenDeliveryFailed` (the config flow needs a distinct
    error: the panel must be re-opened and re-paired). A
    ``storage_failed`` answer means the panel could not persist them.
    """
    status, body = await _post(
        hass,
        panel_url,
        const.PAIR_TOKEN_ENDPOINT,
        {
            "device_id": device_id,
            "token": token,
            "ha_url": ha_url,
            "instance_name": instance_name,
        },
    )
    if _is_success(status) and body.get("ok") is True:
        return
    if body.get("error") == const.PANEL_ERR_STORAGE_FAILED:
        raise PanelStorageFailed
    if body.get("error") == const.PANEL_ERR_NOT_PAIRING:
        raise TokenDeliveryFailed
    raise TokenDeliveryFailed("Panel returned an unexpected token response")


async def async_revoke_credentials(
    hass: HomeAssistant, entry_data: Mapping[str, Any]
) -> None:
    """Revoke a pairing's credentials; safe to call more than once.

    Removing the refresh token invalidates the panel's JWT and invokes
    Home Assistant's WebSocket revoke callback, so a live session is
    closed. The system user is deleted once it owns no tokens; if the
    credentials are already gone this is a no-op.
    """
    refresh_token_id = entry_data.get(const.CONF_REFRESH_TOKEN_ID)
    if refresh_token_id:
        refresh_token = hass.auth.async_get_refresh_token(refresh_token_id)
        if refresh_token is not None:
            hass.auth.async_remove_refresh_token(refresh_token)

    user_id = entry_data.get(const.CONF_USER_ID)
    if user_id:
        user = await hass.auth.async_get_user(user_id)
        if user is not None and not user.refresh_tokens:
            await hass.auth.async_remove_user(user)


async def async_pair(
    hass: HomeAssistant,
    panel_url: str,
    name: str,
    challenge_id: str,
    pin: str,
    ha_url: str,
) -> dict[str, Any]:
    """Run the full pairing dialogue and return the config entry data.

    Orchestrates the three steps above in order and returns the dict to
    store as the config entry ``data``::

        {
            const.CONF_DEVICE_ID: ...,      # also becomes the unique_id
            const.CONF_NAME: ...,
            const.CONF_PANEL_URL: ...,
            const.CONF_HA_URL: ...,
            const.CONF_USER_ID: ...,        # non-sensitive ids only —
            const.CONF_REFRESH_TOKEN_ID: ...,  # never the token itself
            const.CONF_CAPABILITIES: ...,   # e.g. {"relays": 2}
        }

    On any failure the created user/refresh token (if already minted)
    must be cleaned up so a failed pairing leaves no orphan identity
    behind in the auth store.
    """
    device_id, advertised_name, capabilities = await async_confirm_pin(
        hass, panel_url, challenge_id, pin
    )
    if not name:
        name = advertised_name
    user: auth_models.User | None = None
    try:
        user, refresh_token, access_token = await async_create_panel_credentials(
            hass, f"habi-panel-{device_id[:8]} ({name})"
        )
        instance_name = hass.config.location_name or "Home Assistant"
        await async_deliver_token(
            hass,
            panel_url,
            device_id,
            access_token,
            ha_url,
            instance_name,
        )
    except Exception:
        if user is not None:
            await hass.auth.async_remove_user(user)
        raise

    return {
        const.CONF_DEVICE_ID: device_id,
        const.CONF_NAME: name,
        const.CONF_PANEL_URL: panel_url,
        const.CONF_HA_URL: ha_url,
        const.CONF_USER_ID: user.id,
        const.CONF_REFRESH_TOKEN_ID: refresh_token.id,
        const.CONF_CAPABILITIES: capabilities,
    }
