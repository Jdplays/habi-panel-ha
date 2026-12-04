"""Media-card live metadata and progress."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.habi_panel import cards, const, state


def _card(entity: str = "media_player.living_room") -> cards.CardConfig:
    return cards.CardConfig(
        id="card_media",
        component="media_card",
        entity=entity,
        title=None,
        subtitle=None,
        action="none",
        action_target=None,
        popup=None,
        popup_entity=None,
    )


def test_media_card_accepts_media_player_entities() -> None:
    assert cards.card_supports_entity("media_card")
    assert "media_player" in cards.ENTITY_DOMAINS["media_card"]


def test_playing_media_exposes_title_artist_state_and_progress(
    hass: HomeAssistant,
    paired_panel,
) -> None:
    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {
            "friendly_name": "Living room speaker",
            "media_title": "Blue in Green",
            "media_artist": "Miles Davis",
            "media_album_name": "Kind of Blue",
            "media_duration": 337,
            "media_position": 60,
            "media_position_updated_at": dt_util.utcnow() - timedelta(seconds=10),
        },
    )
    card = _card()

    assert state.card_title(hass, card) == "Blue in Green"
    assert state.card_subtitle(hass, paired_panel, card) == "Miles Davis"
    values = state.card_values(hass, card)
    assert values["on"] == 1
    assert values["value"] == "Playing"
    assert values["progress"] == "1:10 / 5:37"
    assert values["progress_pct"] == 21


def test_paused_media_does_not_extrapolate_position(hass: HomeAssistant) -> None:
    hass.states.async_set(
        "media_player.living_room",
        "paused",
        {
            "friendly_name": "Living room speaker",
            "media_duration": 200,
            "media_position": 50,
            "media_position_updated_at": dt_util.utcnow() - timedelta(minutes=5),
        },
    )
    card = _card()
    values = state.card_values(hass, card)
    assert values["on"] == 0
    assert values["value"] == "Paused"
    assert values["progress"] == "0:50 / 3:20"
    assert values["progress_pct"] == 25


def test_media_without_a_track_falls_back_to_the_friendly_name(
    hass: HomeAssistant,
    paired_panel,
) -> None:
    hass.states.async_set(
        "media_player.living_room",
        "idle",
        {"friendly_name": "Living room speaker"},
    )
    card = _card()
    assert state.card_title(hass, card) == "Living room speaker"
    assert state.card_subtitle(hass, paired_panel, card) == ""
    assert state.card_values(hass, card) == {"on": 0, "value": "Idle"}


def test_unknown_media_entity_is_unavailable(hass: HomeAssistant) -> None:
    card = _card("media_player.missing")
    assert state.card_values(hass, card) == {
        "on": 0,
        "value": "Unavailable",
    }


def _document(device_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "revision": 1,
        "device": device_id,
        "screens": [
            {
                "id": "home",
                "instances": [
                    {
                        "component": "media_card",
                        "id": "card_media",
                        "entity": "media_player.living_room",
                        "action": "toggle",
                        "x": 24,
                        "y": 24,
                        "w": 672,
                        "h": 244,
                    }
                ],
            }
        ],
    }


async def test_live_media_card_pushes_progress_and_ticks_while_playing(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """The panel receives media metadata and a fresh progress tick each second."""
    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {
            "friendly_name": "Living room speaker",
            "media_title": "Blue in Green",
            "media_artist": "Miles Davis",
            "media_duration": 337,
            "media_position": 60,
            "media_position_updated_at": dt_util.utcnow(),
        },
    )
    manager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID]),
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
    await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    message = await conn.next_message_of_type(const.TYPE_CARDS)
    assert message is not None
    card = message["cards"][0]
    assert card["id"] == "card_media"
    assert card["title"] == "Blue in Green"
    assert card["subtitle"] == "Miles Davis"
    assert card["values"]["value"] == "Playing"
    assert card["values"]["on"] == 1
    assert card["values"]["progress"] == "1:00 / 5:37"

    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    message = await conn.next_message_of_type(const.TYPE_CARDS)
    assert message is not None
    # The interval tick fired; HA's test clock does not advance with
    # async_fire_time_changed, so assert the payload shape rather than a
    # specific second.
    assert message["cards"][0]["values"]["progress"].endswith("/ 5:37")
    await conn.close()
