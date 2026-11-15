"""One-time pairing dialogue with a panel.

The panel's onboarding screen shows a short-lived, single-use pairing
code (plus a QR). When the admin enters the code in the config flow,
this module plays the HA side of the pairing dance:

    1. ``async_check_code``      verify the code against the panel's
                                  one-time HTTP listener; learn the
                                  panel's device id.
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

The exact request/response shapes are the shared contract with the
firmware repo (``docs/panel-firmware.md``); the endpoint paths and
error strings live in ``const.py``.
"""

from datetime import timedelta
from typing import Any

import homeassistant.auth.models as auth_models
import httpx
from homeassistant.core import HomeAssistant

from . import const


class PairingError(Exception):
    """Base class for pairing failures.

    Subclasses map 1:1 onto config-flow error keys, so the flow can
    surface a specific error to the user without string matching.
    """


class PanelUnreachable(PairingError):
    """The panel's HTTP endpoint could not be reached at all."""


class PinInvalid(PairingError):
    """The panel rejected the displayed PIN."""


class ChallengeExpired(PairingError):
    """The physical-access challenge expired."""


class TooManyAttempts(PairingError):
    """The panel locked the challenge after repeated incorrect PINs."""


class TokenDeliveryFailed(PairingError):
    """The panel refused the token (it left onboarding).

    Distinct from the code errors: the panel must be re-opened and
    re-paired, not just given a new code.
    """


_PAIRING_ERRORS: dict[str, type[PairingError]] = {
    const.PANEL_ERR_INVALID_PIN: PinInvalid,
    const.PANEL_ERR_CHALLENGE_EXPIRED: ChallengeExpired,
    const.PANEL_ERR_TOO_MANY_ATTEMPTS: TooManyAttempts,
}


async def _post(
    panel_url: str, endpoint: str, payload: dict[str, Any]
) -> httpx.Response:
    """POST JSON to the panel, translating transport failures."""
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            return await client.post(f"{panel_url.rstrip('/')}{endpoint}", json=payload)
    except httpx.HTTPError as err:
        raise PanelUnreachable from err


def _response_body(response: httpx.Response) -> dict[str, Any]:
    """Return an object-shaped JSON response, or an empty object."""
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def async_start_pairing(hass: HomeAssistant, panel_url: str) -> str:
    """Ask the panel to display a short-lived physical-access PIN."""
    response = await _post(panel_url, const.PAIR_START_ENDPOINT, {})
    body = _response_body(response)
    if response.is_success:
        challenge_id = body.get("challenge_id")
        if isinstance(challenge_id, str) and challenge_id:
            return challenge_id
    raise PanelUnreachable("Panel did not start a pairing challenge")


async def async_confirm_pin(
    hass: HomeAssistant, panel_url: str, challenge_id: str, pin: str
) -> tuple[str, str]:
    """Confirm the PIN and return ``(device_id, advertised_name)``."""
    response = await _post(
        panel_url,
        const.PAIR_CONFIRM_ENDPOINT,
        {"challenge_id": challenge_id, "pin": pin.replace(" ", "")},
    )
    body = _response_body(response)
    if response.is_success:
        device_id = body.get("device_id")
        name = body.get("name")
        if isinstance(device_id, str) and device_id:
            return device_id, name if isinstance(name, str) and name else "Habi Panel"
        raise PanelUnreachable("Panel returned an invalid confirmation response")

    error = body.get("error")
    error_type = _PAIRING_ERRORS.get(error)
    if error_type is not None:
        raise error_type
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
    ``{"device_id": device_id, "token": token, "ha_url": ha_url}``.

    The panel verifies the pairing is in progress for that device id
    and stores the token in its encrypted NVS partition. A 4xx with
    body ``{"error": const.PANEL_ERR_NOT_PAIRING}`` means the panel
    left onboarding (e.g. the admin cancelled) — raise
    :class:`TokenDeliveryFailed` (the config flow needs a distinct
    error: the panel must be re-opened and re-paired).
    """
    response = await _post(
        panel_url,
        const.PAIR_TOKEN_ENDPOINT,
        {
            "device_id": device_id,
            "token": token,
            "ha_url": ha_url,
            "instance_name": instance_name,
        },
    )
    body = _response_body(response)
    if response.is_success and body.get("ok") is True:
        return
    if body.get("error") == const.PANEL_ERR_NOT_PAIRING:
        raise TokenDeliveryFailed
    raise TokenDeliveryFailed("Panel returned an unexpected token response")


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
        }

    On any failure the created user/refresh token (if already minted)
    must be cleaned up so a failed pairing leaves no orphan identity
    behind in the auth store.
    """
    device_id, advertised_name = await async_confirm_pin(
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
    }
