"""Tests for discovery-first physical-access pairing."""

import homeassistant.auth.models as auth_models
import pytest
from homeassistant.core import HomeAssistant

from custom_components.habi_panel import const, pairing
from fake_panel import PairingCall

HA_URL = "http://192.168.1.10:8123"
DEAD_URL = "http://127.0.0.1:1"


async def _system_users(hass: HomeAssistant) -> list:
    return [u for u in await hass.auth.async_get_users() if u.system_generated]


async def test_start_pairing_requests_pin_on_panel(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    challenge = await pairing.async_start_pairing(hass, fake_panel.url)
    assert challenge == fake_panel.challenge_id
    assert fake_panel.calls == [PairingCall(const.PAIR_START_ENDPOINT, {})]


async def test_confirm_pin_returns_identity(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    identity = await pairing.async_confirm_pin(
        hass, fake_panel.url, fake_panel.challenge_id, "482 193"
    )
    assert identity == (
        fake_panel.device_id,
        "habi-panel-test",
        {"relays": 2},
    )
    assert fake_panel.calls[-1] == PairingCall(
        const.PAIR_CONFIRM_ENDPOINT,
        {"challenge_id": fake_panel.challenge_id, "pin": "482193"},
    )


async def test_confirm_pin_accepts_a_panel_without_capabilities(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    """An older panel omits capabilities; the entry falls back to two relays."""
    fake_panel.confirm_response = (
        200,
        {"device_id": fake_panel.device_id, "name": "habi-panel-test"},
    )
    _, _, capabilities = await pairing.async_confirm_pin(
        hass, fake_panel.url, fake_panel.challenge_id, "482193"
    )
    assert capabilities == {}


@pytest.mark.parametrize(
    ("error", "exception"),
    [
        (const.PANEL_ERR_INVALID_PIN, pairing.PinInvalid),
        (const.PANEL_ERR_CHALLENGE_EXPIRED, pairing.ChallengeExpired),
        (const.PANEL_ERR_TOO_MANY_ATTEMPTS, pairing.TooManyAttempts),
    ],
)
async def test_confirm_pin_errors(
    hass: HomeAssistant, fake_panel, socket_enabled: None, error, exception
) -> None:
    fake_panel.confirm_response = (400, {"error": error})
    with pytest.raises(exception):
        await pairing.async_confirm_pin(hass, fake_panel.url, "challenge", "000000")


async def test_start_unreachable(hass: HomeAssistant, socket_enabled: None) -> None:
    with pytest.raises(pairing.PanelUnreachable):
        await pairing.async_start_pairing(hass, DEAD_URL)


async def test_start_already_paired_is_its_own_error(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    fake_panel.start_response = (400, {"error": const.PANEL_ERR_ALREADY_PAIRED})
    with pytest.raises(pairing.AlreadyPaired):
        await pairing.async_start_pairing(hass, fake_panel.url)


async def test_create_panel_credentials_shape(hass: HomeAssistant) -> None:
    user, refresh_token, access_token = await pairing.async_create_panel_credentials(
        hass, "Kitchen panel"
    )
    assert user.system_generated
    assert refresh_token.token_type == auth_models.TOKEN_TYPE_SYSTEM
    assert refresh_token.expire_at is None
    assert hass.auth.async_validate_access_token(access_token).id == refresh_token.id


async def test_pair_success(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    hass.config.location_name = "My Home"
    data = await pairing.async_pair(
        hass,
        fake_panel.url,
        "Kitchen panel",
        fake_panel.challenge_id,
        fake_panel.pin,
        HA_URL,
    )
    assert [call.path for call in fake_panel.calls] == [
        const.PAIR_CONFIRM_ENDPOINT,
        const.PAIR_TOKEN_ENDPOINT,
    ]
    token_payload = fake_panel.calls[-1].payload
    assert token_payload["device_id"] == fake_panel.device_id
    assert token_payload["ha_url"] == HA_URL
    assert token_payload["instance_name"] == "My Home"
    assert token_payload["token"]
    assert token_payload["token"] not in str(data)
    assert data[const.CONF_DEVICE_ID] == fake_panel.device_id


async def test_token_failure_cleans_up_identity(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    fake_panel.token_response = (400, {"error": const.PANEL_ERR_NOT_PAIRING})
    with pytest.raises(pairing.TokenDeliveryFailed):
        await pairing.async_pair(
            hass,
            fake_panel.url,
            "Panel",
            fake_panel.challenge_id,
            fake_panel.pin,
            HA_URL,
        )
    assert not await _system_users(hass)


async def test_storage_failure_is_distinct_and_cleans_up_identity(
    hass: HomeAssistant, fake_panel, socket_enabled: None
) -> None:
    fake_panel.token_response = (500, {"error": const.PANEL_ERR_STORAGE_FAILED})
    with pytest.raises(pairing.PanelStorageFailed):
        await pairing.async_pair(
            hass,
            fake_panel.url,
            "Panel",
            fake_panel.challenge_id,
            fake_panel.pin,
            HA_URL,
        )
    assert not await _system_users(hass)


async def test_revoke_credentials_is_idempotent(
    hass: HomeAssistant, panel_identity
) -> None:
    data = {
        const.CONF_USER_ID: panel_identity.user_id,
        const.CONF_REFRESH_TOKEN_ID: panel_identity.refresh_token_id,
    }
    await pairing.async_revoke_credentials(hass, data)
    assert hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is None
    assert await hass.auth.async_get_user(panel_identity.user_id) is None
    # Deleting a pairing whose credentials are already gone is harmless.
    await pairing.async_revoke_credentials(hass, data)
