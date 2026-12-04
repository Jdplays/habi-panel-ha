"""Focused smoke tests for the HA-side dynamics runtime."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.habi_panel import const, dynamics, library


def _card(card_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": card_id,
        "component": "main_light_card",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
        **extra,
    }


def _screen(
    *,
    modes: dict[str, Any] | None = None,
    rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    screen: dict[str, Any] = {
        "id": "home",
        "scope": const.SCREEN_SCOPE_GLOBAL,
        "instances": [_card("card_lights"), _card("card_media")],
    }
    if modes is not None:
        screen["modes"] = modes
    if rules is not None:
        screen["rules"] = rules
    return screen


def _state_rule(
    rule_id: str,
    mode: str,
    *,
    to: str = "on",
    **extra: Any,
) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": rule_id,
        "mode": mode,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "to": to,
        },
    }
    rule.update(extra)
    return rule


def _modes() -> dict[str, Any]:
    return {
        "media": {"cards": {"card_lights": {"x": 24, "y": 100}}},
        "wide": {"cards": {"card_media": {"y": 10, "visible": True}}},
    }


async def test_level_state_rule_switches_and_returns_to_default(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {"home": _screen(modes=_modes(), rules=[_state_rule("lights", "media")])},
        3,
        sent.append,
    )
    controller.start()
    assert sent == []

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert len(sent) == 1
    assert sent[0]["type"] == const.TYPE_PRESENTATION
    assert sent[0]["revision"] == 3
    assert sent[0]["presentations"]["home"]["mode"] == "media"
    assert "navigate" not in sent[0]

    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    assert sent[-1]["presentations"]["home"] == {
        "mode": "default",
        "transition_ms": const.DEFAULT_MODE_TRANSITION_MS,
        "cards": [],
    }
    controller.stop()


async def test_initial_activation_never_navigates(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("light.kitchen", "on")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {"home": _screen(modes=_modes(), rules=[_state_rule("lights", "media")])},
        1,
        sent.append,
    )
    controller.start()
    assert len(sent) == 1
    assert "navigate" not in sent[0]
    controller.stop()


async def test_edge_state_rule_navigates_and_expires(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {
            "home": _screen(
                modes=_modes(),
                rules=[
                    _state_rule(
                        "lights",
                        "media",
                        hold=5,
                        navigate=True,
                    )
                ],
            )
        },
        1,
        sent.append,
    )
    controller.start()

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert sent[-1]["navigate"] == "home"

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert sent[-1]["presentations"]["home"]["mode"] == "default"
    controller.stop()


async def test_mode_union_and_visibility(hass: HomeAssistant) -> None:
    hass.states.async_set("light.kitchen", "on")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {
            "home": _screen(
                modes={
                    "media": {
                        "transition_ms": 450,
                        "cards": {
                            "card_lights": {"x": 24, "y": 100},
                            "card_media": {"visible": False},
                        },
                    },
                    "wide": {"cards": {"card_media": {"y": 10}}},
                },
                rules=[_state_rule("lights", "media")],
            )
        },
        1,
        sent.append,
    )
    controller.start()
    presentation = sent[0]["presentations"]["home"]
    assert presentation["transition_ms"] == 450
    cards = {card["id"]: card for card in presentation["cards"]}
    assert list(cards) == ["card_lights", "card_media"]
    assert cards["card_lights"]["y"] == 100
    assert cards["card_media"]["visible"] is False

    controller.activate_test("home", "wide")
    cards = {card["id"]: card for card in sent[-1]["presentations"]["home"]["cards"]}
    # card_lights is touched by another mode, so it reverts to its base rect.
    assert cards["card_lights"] == {
        "id": "card_lights",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
        "visible": True,
    }
    assert cards["card_media"]["y"] == 10
    assert cards["card_media"]["visible"] is True
    controller.stop()


async def test_priority_and_dismiss_suppression(hass: HomeAssistant) -> None:
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {
            "home": _screen(
                modes=_modes(),
                rules=[
                    _state_rule("low", "media", priority=1, dismissible=True),
                    _state_rule("high", "wide", priority=10, dismissible=True),
                ],
            )
        },
        1,
        sent.append,
    )
    controller.start()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "wide"}

    assert controller.dismiss("home", "wide") is True
    assert controller.active_modes() == {"home": "media"}
    assert sent[-1]["presentations"]["home"]["mode"] == "media"

    # A suppressed level rule stays down until its condition goes false.
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "wide"}
    controller.stop()


def test_display_screens_excludes_unknown_and_archived() -> None:
    document: dict[str, Any] = {
        "schema_version": 3,
        "revision": 1,
        "screens": [
            _screen(),
            {**_screen(), "id": "local", "scope": "local", "owner_display_id": "a"},
            {
                **_screen(),
                "id": "old",
                "scope": "local",
                "owner_display_id": "a",
                "archived": True,
            },
        ],
        "displays": {
            "a": {
                "id": "a",
                "name": "A",
                "panel_entry_id": None,
                "order": ["home", "local"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            }
        },
    }
    assert set(library.display_screens(document, "a")) == {"home", "local"}
    assert library.display_screens(document, "missing") == {}


async def test_live_panel_receives_presentation_and_can_dismiss(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    manager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "off")

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
    await conn.next_message_of_type(const.TYPE_HEADER)

    document = {
        "schema_version": 3,
        "revision": 0,
        "screens": [
            _screen(
                modes=_modes(),
                rules=[
                    _state_rule(
                        "lights",
                        "media",
                        dismissible=True,
                    )
                ],
            )
        ],
        "displays": {
            "living_room": {
                "id": "living_room",
                "name": "Living Room",
                "panel_entry_id": paired_panel.entry_id,
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            }
        },
    }
    await manager.async_save_library(document)

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None
    assert response["success"] is True
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await conn.close()


async def test_for_delay_before_activation(hass: HomeAssistant) -> None:
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        {
            "home": _screen(
                modes=_modes(),
                rules=[
                    {
                        **_state_rule("lights", "media"),
                        "when": {
                            "type": "state",
                            "entity": "light.kitchen",
                            "to": "on",
                            "for": 5,
                        },
                    }
                ],
            )
        },
        1,
        sent.append,
    )
    controller.start()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert sent == []

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()
