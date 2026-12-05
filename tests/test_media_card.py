"""Media-card live metadata and progress."""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant, ServiceRegistry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.habi_panel import cards, const, media, state
from custom_components.habi_panel.session import PanelSession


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


def _play(hass: HomeAssistant, **attributes: Any) -> None:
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
            **attributes,
        },
    )


async def _drain(conn: Any, timeout: float = 0.2) -> list[dict[str, Any]]:
    """Every message already queued (or arriving inside the timeout)."""
    messages: list[dict[str, Any]] = []
    while (message := await conn.next_message_or_none(timeout)) is not None:
        messages.append(message)
    return messages


async def _media_frames(conn: Any) -> list[dict[str, Any]]:
    """Collect one complete artwork stream."""
    frames: list[dict[str, Any]] = []
    while True:
        message = await conn.next_message_of_type(const.TYPE_MEDIA)
        assert message is not None
        frames.append(message)
        if message["last"]:
            return frames


@pytest.mark.parametrize(
    ("action", "service"),
    [
        ("media_previous", "media_previous_track"),
        ("media_play_pause", "media_play_pause"),
        ("media_next", "media_next_track"),
    ],
)
async def test_media_transport_actions_call_the_media_player(
    action: str,
    service: str,
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """The media buttons are direct controls, not the card's tap action."""
    manager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID]),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
    await conn.next_message()  # bootstrap
    await conn.next_message()  # cards

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(const.TYPE_ACTION, card="card_media", action=action)
    assert response["success"] is True
    call.assert_awaited_once_with(
        "media_player",
        service,
        {"entity_id": "media_player.living_room"},
        blocking=True,
    )
    await conn.close()


async def test_media_transport_action_rejects_other_cards(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": paired_panel.data[const.CONF_DEVICE_ID],
        "screens": [
            {
                "id": "home",
                "instances": [
                    {
                        "component": "main_light_card",
                        "id": "card_light",
                        "entity": "light.kitchen",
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
    manager = hass.data[const.DOMAIN]
    await manager.async_save_layout(paired_panel, document)
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
    await conn.next_message()  # bootstrap
    await conn.next_message()  # cards

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(
            const.TYPE_ACTION, card="card_light", action="media_play_pause"
        )
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    call.assert_not_awaited()
    await conn.close()


async def test_hello_streams_cover_art_in_chunks(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """Artwork is one stream of <=6 KiB raw chunks, base64 encoded."""
    payload = bytes(range(256)) * 60  # 15 KiB -> three frames
    _play(hass)
    manager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID]),
    )

    calls: list[str | None] = []

    async def fake_get_artwork(_hass, _entity_id, identity=None):
        calls.append(identity)
        return media.Artwork(key=identity or "none", data=payload)

    with patch.object(media, "async_get_artwork", new=fake_get_artwork):
        conn = await connect_panel(hass.http.app, panel_identity.access_token)
        await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
        await conn.next_message()  # bootstrap
        await conn.next_message_of_type(const.TYPE_CARDS)

        frames = await _media_frames(conn)

        assert len(frames) == 3
        assert [frame["seq"] for frame in frames] == [0, 1, 2]
        assert [frame["last"] for frame in frames] == [False, False, True]
        assert {frame["stream"] for frame in frames} == {0}
        assert {frame["card"] for frame in frames} == {"card_media"}
        assert {frame["mime"] for frame in frames} == {"image/jpeg"}
        decoded = [base64.b64decode(frame["data"]) for frame in frames]
        assert all(len(chunk) <= const.MEDIA_CHUNK_BYTES for chunk in decoded)
        assert b"".join(decoded) == payload
        assert len(calls) == 1

        # Progress/position updates keep the same identity: no fetch, no
        # re-encode, no frame, even though the card values are still pushed.
        for position in range(90, 96):
            _play(hass, media_position=position)
        await hass.async_block_till_done()
        assert const.TYPE_MEDIA not in {
            message.get("type") for message in await _drain(conn)
        }
        assert len(calls) == 1

        # A new track is a new identity: one more fetch and the next stream
        # starts at seq 0.
        _play(hass, media_title="So What", media_position=0)
        await hass.async_block_till_done()
        frames = await _media_frames(conn)
        assert len(calls) == 2
        assert frames[0]["stream"] == 1
        assert frames[0]["seq"] == 0
        assert frames[-1]["last"] is True

        assert manager.is_connected(paired_panel.entry_id)
        await conn.close()


async def test_artwork_fetch_failure_sends_no_frames(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A provider failure is a quiet no-op; card values still flow."""
    _play(hass)
    manager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID]),
    )

    with patch.object(
        media,
        "async_get_artwork",
        new=AsyncMock(side_effect=RuntimeError("provider down")),
    ):
        conn = await connect_panel(hass.http.app, panel_identity.access_token)
        await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
        assert (await conn.next_message())["type"] == const.TYPE_BOOTSTRAP
        assert (await conn.next_message())["type"] == const.TYPE_CARDS
        await hass.async_block_till_done()
        assert const.TYPE_MEDIA not in {
            message.get("type") for message in await _drain(conn)
        }
        assert manager.is_connected(paired_panel.entry_id)
        await conn.close()


class _Recorder:
    """Just the connection surface artwork delivery uses."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def send_message(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


async def test_identical_updates_do_not_cancel_a_slow_fetch(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    """The candidate identity guards the in-flight task, not the clock."""
    manager = hass.data[const.DOMAIN]
    recorder = _Recorder()
    key = (paired_panel.entry_id, "card_media")
    manager._sessions[paired_panel.entry_id] = PanelSession(
        entry=paired_panel,
        device_id=paired_panel.data[const.CONF_DEVICE_ID],
        connection=recorder,
    )
    _play(hass)
    identity = media.identity_from_state(hass.states.get("media_player.living_room"))
    assert identity is not None

    release = asyncio.Event()
    calls: list[str | None] = []

    async def slow_fetch(_hass, _entity_id, identity=None):
        calls.append(identity)
        await release.wait()
        return media.Artwork(key=identity or "none", data=b"art")

    with patch.object(media, "async_get_artwork", new=slow_fetch):
        manager._schedule_artwork(
            paired_panel,
            "card_media",
            "media_player.living_room",
        )
        await asyncio.sleep(0)
        task = manager._artwork_tasks[key]

        for position in range(70, 75):
            _play(hass, media_position=position)
            manager._schedule_artwork(
                paired_panel,
                "card_media",
                "media_player.living_room",
            )

        assert not task.cancelled()
        assert calls == [identity]

        release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    assert calls == [identity]
    assert len(recorder.messages) == 1
    frame = recorder.messages[0]
    assert frame["type"] == const.TYPE_MEDIA
    assert frame["seq"] == 0
    assert frame["last"] is True
    assert manager._artwork[key] == identity
    assert key not in manager._artwork_tasks
