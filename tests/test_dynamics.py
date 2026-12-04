"""Adversarial tests for the HA-side dynamics runtime and protocol.

The developer smoke tests (``test_dynamics_smoke.py``) cover the happy
path; these tests pin down the boundaries: trigger gating, numeric
comparisons, time/day scheduling, holds, dismiss suppression, priority
ties, display scoping, presentation merging, the synthetic test rule, the
live session hooks, and the admin WebSocket surface.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from custom_components.habi_panel import const, dynamics, library
from custom_components.habi_panel.session import SessionManager

# ---------------------------------------------------------------------------
# Fixtures and helpers.
# ---------------------------------------------------------------------------


class _Clock:
    """A controllable replacement for ``dt_util.now`` in the runtime."""

    def __init__(self) -> None:
        self.now: datetime = dt_util.now().replace(second=0, microsecond=0)

    def set(self, value: datetime) -> None:
        self.now = value


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Freeze the runtime's notion of "now" while timers fire normally."""
    fake = _Clock()
    monkeypatch.setattr(dynamics.dt_util, "now", lambda: fake.now)
    return fake


class _Monotonic:
    """A controllable replacement for the runtime's hold clock."""

    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


@pytest.fixture
def monotonic(monkeypatch: pytest.MonkeyPatch) -> _Monotonic:
    """Drive held-rule deadlines without waiting for real time."""
    fake = _Monotonic()
    monkeypatch.setattr(dynamics.time, "monotonic", fake)
    return fake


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
    screen_id: str = "home",
    instances: list[dict[str, Any]] | None = None,
    modes: dict[str, Any] | None = None,
    rules: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    screen: dict[str, Any] = {
        "id": screen_id,
        "scope": const.SCREEN_SCOPE_GLOBAL,
        "instances": (
            instances
            if instances is not None
            else [_card("card_lights"), _card("card_media", x=364)]
        ),
    }
    if modes is not None:
        screen["modes"] = modes
    if rules is not None:
        screen["rules"] = rules
    screen.update(extra)
    return screen


def _modes() -> dict[str, Any]:
    return {
        "media": {"cards": {"card_lights": {"y": 100}}},
        "wide": {"cards": {"card_media": {"y": 10}}},
    }


def _state_rule(
    rule_id: str = "rule",
    mode: str = "media",
    *,
    entity: str = "light.kitchen",
    to: str = "on",
    **extra: Any,
) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": rule_id,
        "mode": mode,
        "when": {"type": "state", "entity": entity, "to": to},
    }
    rule.update(extra)
    return rule


def _controller(
    hass: HomeAssistant,
    screens: dict[str, Any],
    sent: list[dict[str, Any]],
    *,
    display_id: str | None = None,
    revision: int = 1,
) -> dynamics.DynamicsController:
    controller = dynamics.DynamicsController(
        hass,
        "entry",
        screens,
        revision,
        sent.append,
        display_id=display_id,
    )
    controller.start()
    return controller


def _library(
    entry_id: str,
    screen: dict[str, Any],
    *,
    screen_id: str = "home",
    display_id: str = "living_room",
) -> dict[str, Any]:
    return {
        "schema_version": const.LIBRARY_SCHEMA_VERSION,
        "revision": 0,
        "screens": [screen],
        "displays": {
            display_id: {
                "id": display_id,
                "name": "Living Room",
                "panel_entry_id": entry_id,
                "order": [screen_id],
                "home": screen_id,
                "return_after": const.DEFAULT_RETURN_AFTER,
                "header": {"enabled": True},
            }
        },
    }


def _library_assigned(
    entry_id: str,
    screen: dict[str, Any],
    assigned: str,
    *,
    display_ids: tuple[str, ...] = ("a", "b"),
    screen_id: str = "home",
) -> dict[str, Any]:
    """A library with several displays; exactly one is assigned to the entry."""
    displays = {
        display_id: {
            "id": display_id,
            "name": display_id.upper(),
            "panel_entry_id": entry_id if display_id == assigned else None,
            "order": [screen_id],
            "home": screen_id,
            "return_after": const.DEFAULT_RETURN_AFTER,
            "header": {"enabled": True},
        }
        for display_id in display_ids
    }
    return {
        "schema_version": const.LIBRARY_SCHEMA_VERSION,
        "revision": 0,
        "screens": [screen],
        "displays": displays,
    }


async def _hello(conn: Any, device_id: str) -> dict[str, Any] | None:
    return await conn.send(const.TYPE_HELLO, device=device_id)


async def _assert_no_message_of_type(
    conn: Any,
    msg_type: str,
    timeout: float = 0.3,
) -> None:
    """Consume messages for a moment; fail if ``msg_type`` ever arrives."""
    while True:
        message = await conn.next_message_or_none(timeout)
        if message is None:
            return
        assert message.get("type") != msg_type


# ---------------------------------------------------------------------------
# 1. ``from`` gating for edge-triggered state rules.
# ---------------------------------------------------------------------------


async def test_state_for_delay_survives_attribute_only_change(
    hass: HomeAssistant,
) -> None:
    """A still-true condition keeps its ``for`` window across attribute churn.

    The documented contract is that ``for`` requires the condition to stay
    true continuously; an on->on attribute update does not make it false.
    """
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "lights",
        "mode": "media",
        "hold": 30,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
            "for": 5,
        },
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    # Brightness changes while the light is still on; the condition holds.
    hass.states.async_set("light.kitchen", "on", {"brightness": 200})
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_state_from_gating_survives_attribute_only_change(
    hass: HomeAssistant,
) -> None:
    """An on->on attribute update must not swallow the next real off->on."""
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "lights",
        "mode": "media",
        "hold": 5,
        "dismissible": True,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
        },
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    assert sent == []

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    assert sent[-1]["presentations"]["home"]["mode"] == "media"

    # Let the hold expire; the rule is now inactive but its condition is
    # still true.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    # Attribute-only change: old_state.state is "on", not the rule's "from".
    hass.states.async_set("light.kitchen", "on", {"brightness": 200})
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    # The real edge still fires.
    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


# ---------------------------------------------------------------------------
# 2. Numeric triggers.
# ---------------------------------------------------------------------------


async def test_numeric_above_boundary_and_non_numeric_state(
    hass: HomeAssistant,
) -> None:
    """``above`` is strict; non-numeric states never match."""
    hass.states.async_set("sensor.room", "10")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "warm",
        "mode": "media",
        "when": {"type": "numeric", "entity": "sensor.room", "above": 10},
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    assert sent == []

    hass.states.async_set("sensor.room", "10.5")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    hass.states.async_set("sensor.room", "10")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("sensor.room", "unavailable")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}
    assert sent[-1]["presentations"]["home"]["mode"] == "default"

    hass.states.async_set("sensor.room", "11")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_numeric_below_boundary(hass: HomeAssistant) -> None:
    """``below`` is strict and survives junk states."""
    hass.states.async_set("sensor.room", "20")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "cold",
        "mode": "media",
        "when": {"type": "numeric", "entity": "sensor.room", "below": 20},
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    assert sent == []

    hass.states.async_set("sensor.room", "19.9")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    hass.states.async_set("sensor.room", "20")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("sensor.room", "not-a-number")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("sensor.room", "19")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_numeric_for_delay_and_cancel(hass: HomeAssistant) -> None:
    """A numeric ``for`` delay waits, and a false condition cancels it."""
    hass.states.async_set("sensor.room", "5")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "warm",
        "mode": "media",
        "when": {
            "type": "numeric",
            "entity": "sensor.room",
            "above": 10,
            "for": 5,
        },
    }
    first = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    hass.states.async_set("sensor.room", "11")
    await hass.async_block_till_done()
    assert sent == []
    assert first.active_modes() == {}

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert first.active_modes() == {"home": "media"}
    first.stop()

    sent.clear()
    hass.states.async_set("sensor.room", "11")
    second = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    hass.states.async_set("sensor.room", "5")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert second.active_modes() == {}
    second.stop()


# ---------------------------------------------------------------------------
# 3. Time triggers.
# ---------------------------------------------------------------------------


async def test_time_trigger_fires_reschedules_and_expires(
    hass: HomeAssistant,
    clock: _Clock,
) -> None:
    """A time rule fires on its minute, reschedules daily, and honors hold."""
    base = clock.now
    target = base + timedelta(minutes=2)
    at = target.strftime("%H:%M")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "morning",
        "mode": "media",
        "hold": 5,
        "dismissible": True,
        "when": {"type": "time", "at": at},
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    assert sent == []

    # Nothing fires before the scheduled minute.
    clock.set(target - timedelta(seconds=10))
    async_fire_time_changed(hass, target - timedelta(seconds=10))
    await hass.async_block_till_done()
    assert sent == []
    assert controller.active_modes() == {}

    # It fires at the right time.
    clock.set(target)
    async_fire_time_changed(hass, target + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    # Hold expiry returns to default.
    async_fire_time_changed(hass, target + timedelta(seconds=7))
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    # The next occurrence was scheduled for the following day.
    next_day = target + timedelta(days=1)
    clock.set(next_day)
    async_fire_time_changed(hass, next_day + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_time_trigger_respects_days(
    hass: HomeAssistant,
    clock: _Clock,
) -> None:
    """A day filter skips today's occurrence for the next allowed weekday."""
    base = clock.now
    first = base + timedelta(minutes=2)
    at = first.strftime("%H:%M")
    allowed = const.WEEKDAYS[(first + timedelta(days=1)).weekday()]
    rule = {
        "id": "weekday",
        "mode": "media",
        "when": {"type": "time", "at": at, "days": [allowed]},
    }
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )

    # Today's occurrence is not an allowed day, so it must not fire.
    clock.set(first)
    async_fire_time_changed(hass, first + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert sent == []
    assert controller.active_modes() == {}

    target = first + timedelta(days=1)
    clock.set(target)
    async_fire_time_changed(hass, target + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_dismiss_deactivates_a_time_rule(
    hass: HomeAssistant,
    clock: _Clock,
) -> None:
    """Dismissing an active time rule returns the screen to default."""
    target = clock.now + timedelta(minutes=2)
    rule = {
        "id": "reminder",
        "mode": "media",
        "dismissible": True,
        "when": {"type": "time", "at": target.strftime("%H:%M")},
    }
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    clock.set(target)
    async_fire_time_changed(hass, target + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    assert controller.dismiss("home", "media") is True
    assert controller.active_modes() == {}
    assert sent[-1]["presentations"]["home"]["mode"] == "default"
    controller.stop()


# ---------------------------------------------------------------------------
# 4. Event triggers.
# ---------------------------------------------------------------------------


async def test_event_trigger_fires_holds_and_dismisses(
    hass: HomeAssistant,
) -> None:
    """A bus event activates; hold expires; a fresh event can be dismissed."""
    event_type = "habi_panel_test_event"
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "doorbell",
        "mode": "media",
        "hold": 5,
        "dismissible": True,
        "when": {"type": "event", "event": event_type},
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    assert sent == []

    hass.bus.async_fire(event_type)
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.bus.async_fire(event_type)
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    assert controller.dismiss("home", "media") is True
    assert controller.active_modes() == {}
    assert controller.dismiss("home", "media") is False
    controller.stop()


# ---------------------------------------------------------------------------
# 5. Priority and activation order.
# ---------------------------------------------------------------------------


async def test_priority_and_sequence_winner_takeover(hass: HomeAssistant) -> None:
    """Higher priority wins; ties go to the latest; the next takes over."""
    for entity in ("light.a", "light.b", "light.c"):
        hass.states.async_set(entity, "off")
    modes = {
        "mode_a": {"cards": {"card_lights": {"y": 100}}},
        "mode_b": {"cards": {"card_lights": {"y": 120}}},
        "mode_c": {"cards": {"card_lights": {"y": 140}}},
    }
    rules = [
        _state_rule("a", "mode_a", entity="light.a", priority=5),
        _state_rule("b", "mode_b", entity="light.b", priority=5),
        _state_rule("c", "mode_c", entity="light.c", priority=10),
    ]
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(modes=modes, rules=rules)},
        sent,
    )

    hass.states.async_set("light.a", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "mode_a"}

    hass.states.async_set("light.b", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "mode_b"}

    hass.states.async_set("light.c", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "mode_c"}

    hass.states.async_set("light.c", "off")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "mode_b"}

    hass.states.async_set("light.b", "off")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "mode_a"}

    hass.states.async_set("light.a", "off")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}
    assert sent[-1]["presentations"]["home"]["mode"] == "default"
    controller.stop()


# ---------------------------------------------------------------------------
# 6. Display scoping.
# ---------------------------------------------------------------------------


async def test_display_scoping_filters_rules(hass: HomeAssistant) -> None:
    """A controller ignores rules scoped only to another display."""
    hass.states.async_set("light.kitchen", "off")
    hass.states.async_set("light.other", "off")
    modes = {
        "from_a": {"cards": {"card_lights": {"y": 100}}},
        "from_b": {"cards": {"card_lights": {"y": 120}}},
        "shared": {"cards": {"card_lights": {"y": 140}}},
    }
    rules = [
        _state_rule(
            "a",
            "from_a",
            priority=5,
            dismissible=True,
            displays=["a"],
        ),
        _state_rule(
            "b",
            "from_b",
            entity="light.other",
            priority=10,
            displays=["b"],
        ),
        _state_rule("shared", "shared", priority=1, dismissible=True),
    ]
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(modes=modes, rules=rules)},
        sent,
        display_id="a",
    )

    hass.states.async_set("light.other", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "from_a"}

    assert controller.dismiss("home", "from_a") is True
    assert controller.active_modes() == {"home": "shared"}
    assert controller.dismiss("home", "shared") is True
    assert controller.active_modes() == {}
    controller.stop()


# ---------------------------------------------------------------------------
# 7. Presentation merging.
# ---------------------------------------------------------------------------


async def test_presentation_switching_merges_touched_cards(
    hass: HomeAssistant,
) -> None:
    """Switching modes reverts cards only touched by the old mode."""
    instances = [
        _card("card_lights"),
        _card("card_media", x=364, visible=False),
    ]
    modes = {
        "a": {
            "transition_ms": 250,
            "cards": {
                "card_lights": {"x": 50},
                "card_media": {"visible": True},
            },
        },
        "b": {
            "transition_ms": 700,
            "cards": {"card_media": {"y": 10}},
        },
    }
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(instances=instances, modes=modes)},
        sent,
    )
    assert sent == []

    assert controller.activate_test("home", "a") is True
    presentation = sent[-1]["presentations"]["home"]
    assert presentation["transition_ms"] == 250
    assert [card["id"] for card in presentation["cards"]] == [
        "card_lights",
        "card_media",
    ]
    cards = {card["id"]: card for card in presentation["cards"]}
    assert cards["card_lights"]["x"] == 50
    assert cards["card_media"]["visible"] is True

    assert controller.activate_test("home", "b") is True
    presentation = sent[-1]["presentations"]["home"]
    assert presentation["transition_ms"] == 700
    cards = {card["id"]: card for card in presentation["cards"]}
    # Only A touched card_lights, so B reverts it to its base rect.
    assert cards["card_lights"] == {
        "id": "card_lights",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
        "visible": True,
    }
    # B does not mention visibility, so the base visible:false survives.
    assert cards["card_media"]["visible"] is False
    assert cards["card_media"]["y"] == 10

    assert controller.dismiss("home", "b") is True
    assert sent[-1]["presentations"]["home"] == {
        "mode": "default",
        "transition_ms": const.DEFAULT_MODE_TRANSITION_MS,
        "cards": [],
    }
    controller.stop()


# ---------------------------------------------------------------------------
# 8. Dismiss behaviour.
# ---------------------------------------------------------------------------


async def test_dismiss_level_rule_is_suppressed_until_condition_false(
    hass: HomeAssistant,
) -> None:
    """A dismissed level rule stays down until its condition clears."""
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    rule = _state_rule("lights", "media", dismissible=True)
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    assert controller.dismiss("home", "media") is True
    assert controller.active_modes() == {}

    # Attribute-only churn does not lift the suppression.
    hass.states.async_set("light.kitchen", "on", {"brightness": 5})
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    assert controller.active_modes() == {}

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_dismiss_edge_rule_and_unknown_targets(hass: HomeAssistant) -> None:
    """Edge rules deactivate; unknown or inactive dismissals return false."""
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "edge",
        "mode": "media",
        "hold": 100,
        "dismissible": True,
        "when": {"type": "state", "entity": "light.kitchen", "to": "on"},
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    assert controller.dismiss("nope", "media") is False
    assert controller.dismiss("home", "nope") is False
    assert controller.dismiss("home", "media") is True
    assert controller.active_modes() == {}

    # The hold timer was cancelled, not merely left to expire.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=101))
    await hass.async_block_till_done()
    assert controller.active_modes() == {}
    assert controller.dismiss("home", "media") is False
    controller.stop()


# ---------------------------------------------------------------------------
# 9. The synthetic test rule.
# ---------------------------------------------------------------------------


async def test_activate_test_replaces_and_expires(hass: HomeAssistant) -> None:
    """A new test rule replaces the previous one and obeys its hold."""
    sent: list[dict[str, Any]] = []
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes())},
        sent,
    )
    assert controller.activate_test("missing", "media") is False
    assert controller.activate_test("home", "missing") is False

    assert controller.activate_test("home", "media", hold=5) is True
    assert controller.active_modes() == {"home": "media"}

    # Replacing the test rule removes the first one entirely.
    assert controller.activate_test("home", "wide") is True
    assert controller.active_modes() == {"home": "wide"}
    assert controller.dismiss("home", "wide") is True
    assert controller.active_modes() == {}

    # A fresh held test rule expires on its own.
    assert controller.activate_test("home", "media", hold=5) is True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert controller.active_modes() == {}
    controller.stop()


async def test_activate_test_overrides_real_rule_and_hold_zero_stays(
    hass: HomeAssistant,
) -> None:
    """Priority lets the test rule win; hold=0 lasts until dismissed."""
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    real = _state_rule("real", "media", priority=1)
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[real])},
        sent,
    )
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    assert controller.activate_test("home", "wide", hold=0) is True
    assert controller.active_modes() == {"home": "wide"}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3600))
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "wide"}

    # Dismissing the test rule lets the still-active real rule take over.
    assert controller.dismiss("home", "wide") is True
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


# ---------------------------------------------------------------------------
# 10. Live session hooks.
# ---------------------------------------------------------------------------


async def test_live_hello_pushes_active_state_without_navigate(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """A state already true at hello is pushed, but does not navigate."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    document = _library(
        paired_panel.entry_id,
        _screen(
            modes=_modes(),
            rules=[_state_rule("lights", "media", dismissible=True)],
        ),
    )
    await manager.async_save_library(document)

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    response = await _hello(conn, panel_identity.device_id)
    assert response is not None and response["success"] is True

    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert "navigate" not in message
    assert message["presentations"]["home"]["mode"] == "media"
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    await conn.close()
    await hass.async_block_till_done()
    # The runtime survives a disconnect so dismissals and timed activations
    # are not lost; it re-sends the snapshot on the next hello.
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    response = await _hello(conn, panel_identity.device_id)
    assert response is not None and response["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert "navigate" not in message
    assert message["presentations"]["home"]["mode"] == "media"
    await conn.close()


async def test_live_dismiss_protocol_and_library_reconfigure(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Dismiss before hello errors; a save rebuilds the live runtime."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None
    assert response["success"] is False
    assert response["error"]["code"] == const.ERR_PROTOCOL_ORDER

    response = await _hello(conn, panel_identity.device_id)
    assert response is not None and response["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"

    # Saving a new library while live stops the old runtime and starts the
    # new rules; this one triggers on "off" and selects "wide".
    updated = _library(
        paired_panel.entry_id,
        _screen(
            modes=_modes(),
            rules=[_state_rule("lights", "wide", to="off", dismissible=True)],
        ),
    )
    await manager.async_save_library(updated)
    # The old "media" mode is stale for the rebuilt runtime, so HA first
    # resets that screen before the new rule can fire.
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "default"

    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "wide"
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "wide"}

    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="wide",
    )
    assert response is not None
    assert response["success"] is True
    assert response["result"] == {"dismissed": True}
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await conn.close()


async def test_live_library_without_modes_or_rules_pushes_no_presentation(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """A plain library starts a runtime that never pushes a presentation."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_library(_library(paired_panel.entry_id, _screen()))

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    response = await _hello(conn, panel_identity.device_id)
    assert response is not None and response["success"] is True
    await conn.next_message_of_type(const.TYPE_HEADER)

    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await conn.close()


# ---------------------------------------------------------------------------
# 11. Admin WebSocket commands.
# ---------------------------------------------------------------------------


async def test_ws_dynamics_get_and_test_flow(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
    hass_ws_client: Any,
) -> None:
    """The admin commands cover offline, no-display, invalid, and valid cases."""
    from custom_components.habi_panel import layout_api

    assert callable(layout_api.ws_get_dynamics)
    assert callable(layout_api.ws_test_dynamics)

    manager: SessionManager = hass.data[const.DOMAIN]
    client = await hass_ws_client(hass)

    await client.send_json({"id": 1, "type": const.WS_TYPE_DYNAMICS_GET})
    response = await client.receive_json()
    assert response["success"] is True
    assert response["result"] == {"panels": {}}

    # Offline panel.
    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "home",
            "mode": "media",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert "not connected" in response["error"]["message"]

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    response = await _hello(conn, panel_identity.device_id)
    assert response is not None and response["success"] is True

    # No display assigned to the panel.
    await client.send_json(
        {
            "id": 3,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "home",
            "mode": "media",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert "no assigned display" in response["error"]["message"]

    await manager.async_save_library(
        _library(paired_panel.entry_id, _screen(modes=_modes()))
    )

    # Unknown screen.
    await client.send_json(
        {
            "id": 4,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "missing",
            "mode": "media",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert "not reachable" in response["error"]["message"]

    # Unknown mode.
    await client.send_json(
        {
            "id": 5,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "home",
            "mode": "missing",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert "has no mode" in response["error"]["message"]

    # A valid mode is pushed to the live panel.
    await client.send_json(
        {
            "id": 6,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "home",
            "mode": "media",
        }
    )
    response = await client.receive_json()
    assert response["success"] is True
    assert response["result"] == {
        "pushed": True,
        "screen": "home",
        "mode": "media",
    }
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"

    await client.send_json({"id": 7, "type": const.WS_TYPE_DYNAMICS_GET})
    response = await client.receive_json()
    assert response["result"] == {"panels": {paired_panel.entry_id: {"home": "media"}}}
    await conn.close()


async def test_ws_dynamics_commands_require_admin(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client: Any,
) -> None:
    """A non-admin user cannot read or trigger dynamics."""
    user = MockUser().add_to_hass(hass)
    refresh_token = await hass.auth.async_create_refresh_token(
        user,
        client_id="test-client",
        client_name="not-an-admin",
    )
    access_token = hass.auth.async_create_access_token(refresh_token)
    client = await hass_ws_client(hass, access_token=access_token)

    await client.send_json({"id": 1, "type": const.WS_TYPE_DYNAMICS_GET})
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "unauthorized"

    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_DYNAMICS_TEST,
            "entry_id": paired_panel.entry_id,
            "screen": "home",
            "mode": "media",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# 12. Library display reachability.
# ---------------------------------------------------------------------------


def test_display_screens_follows_navigate_targets_and_excludes_archived() -> None:
    """Reachable navigate targets are included; archived/unowned screens are not."""
    document: dict[str, Any] = {
        "schema_version": const.LIBRARY_SCHEMA_VERSION,
        "revision": 1,
        "screens": [
            _screen(
                instances=[
                    {
                        "id": "card_home",
                        "component": "main_light_card",
                        "x": 24,
                        "y": 196,
                        "w": 320,
                        "h": 148,
                        "action": "navigate",
                        "action_target": "detail",
                    }
                ]
            ),
            _screen(screen_id="detail"),
            _screen(
                screen_id="local_home",
                scope=const.SCREEN_SCOPE_LOCAL,
                owner_display_id="a",
                instances=[
                    {
                        "id": "card_local",
                        "component": "main_light_card",
                        "x": 24,
                        "y": 196,
                        "w": 320,
                        "h": 148,
                        "action": "navigate",
                        "action_target": "local_detail",
                    }
                ],
            ),
            _screen(
                screen_id="local_detail",
                scope=const.SCREEN_SCOPE_LOCAL,
                owner_display_id="a",
            ),
            _screen(
                screen_id="old",
                scope=const.SCREEN_SCOPE_LOCAL,
                owner_display_id="a",
                archived=True,
            ),
            _screen(
                screen_id="b_only",
                scope=const.SCREEN_SCOPE_LOCAL,
                owner_display_id="b",
            ),
        ],
        "displays": {
            "a": {
                "id": "a",
                "name": "A",
                "panel_entry_id": None,
                "order": ["home", "old", "local_home", "missing"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            },
            "b": {
                "id": "b",
                "name": "B",
                "panel_entry_id": None,
                "order": ["b_only"],
                "home": "b_only",
                "return_after": 30,
                "header": {"enabled": True},
            },
        },
    }

    assert set(library.display_screens(document, "a")) == {
        "home",
        "detail",
        "local_home",
        "local_detail",
    }
    assert set(library.display_screens(document, "b")) == {"b_only"}
    assert library.display_screens(document, "missing") == {}


# ---------------------------------------------------------------------------
# 13. Empty dynamics.
# ---------------------------------------------------------------------------


async def test_screen_without_modes_or_rules_never_pushes(
    hass: HomeAssistant,
) -> None:
    """No modes/rules means no controller output and no crash."""
    sent: list[dict[str, Any]] = []
    controller = _controller(hass, {"home": _screen()}, sent)
    assert sent == []
    assert controller.active_modes() == {}

    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert sent == []
    assert controller.active_modes() == {}
    controller.stop()


# ---------------------------------------------------------------------------
# 14. Runtime lifecycle across saves, reconnects, and resets.
# ---------------------------------------------------------------------------


async def test_metadata_save_preserves_a_dismissed_level_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Card metadata changes keep the controller and its suppression."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"

    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None and response["success"] is True
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    controller = manager._dynamics[paired_panel.entry_id]

    # Only the card title changes: not part of the dynamics signature.
    updated = _library(
        paired_panel.entry_id,
        _screen(
            instances=[
                _card("card_lights", title="Kitchen lights"),
                _card("card_media", x=364),
            ],
            modes=_modes(),
            rules=[_state_rule("lights", "media", dismissible=True)],
        ),
    )
    await manager.async_save_library(updated)
    await hass.async_block_till_done()

    assert manager._dynamics[paired_panel.entry_id] is controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)

    # Attribute-only churn still does not lift the suppression.
    hass.states.async_set("light.kitchen", "on", {"brightness": 25})
    await hass.async_block_till_done()
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_unrelated_screen_mode_save_preserves_a_dismissed_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """An unrelated reachable screen's mode change must not re-arm a dismissal."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    first = _library(
        paired_panel.entry_id,
        _screen(
            modes=_modes(),
            rules=[_state_rule("lights", "media", dismissible=True)],
        ),
    )
    first["screens"].append(
        _screen(
            screen_id="second",
            instances=[_card("second_lights"), _card("second_media")],
            modes={"detail": {"cards": {"second_lights": {"y": 200}}}},
        )
    )
    first["displays"]["living_room"]["order"] = ["home", "second"]
    await manager.async_save_library(first)

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"

    try:
        response = await conn.send(
            const.TYPE_DISMISS,
            screen="home",
            mode="media",
        )
        assert response is not None and response["success"] is True
        assert manager.dynamics_state()[paired_panel.entry_id] == {}

        # Only a card rect in "second" changes; "home" and its rule are
        # untouched, so the dismissal should survive.
        second = _library(
            paired_panel.entry_id,
            first["screens"][0],
        )
        second["screens"].append(
            _screen(
                screen_id="second",
                instances=[_card("second_lights"), _card("second_media")],
                modes={"detail": {"cards": {"second_lights": {"y": 210}}}},
            )
        )
        second["displays"]["living_room"]["order"] = ["home", "second"]
        await manager.async_save_library(second)
        await hass.async_block_till_done()

        assert manager.dynamics_state()[paired_panel.entry_id] == {}
        await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)
    finally:
        manager.unload_dynamics(paired_panel.entry_id)
        await conn.close()


async def test_reconnect_preserves_a_dismissed_level_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Suppression survives a disconnect and the hello snapshot stays empty."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await conn.next_message_of_type(const.TYPE_PRESENTATION)
    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None and response["success"] is True
    controller = manager._dynamics[paired_panel.entry_id]

    await conn.close()
    await hass.async_block_till_done()
    assert manager._dynamics[paired_panel.entry_id] is controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    # Suppression is still armed, then clears on a real false->true edge.
    hass.states.async_set("light.kitchen", "on", {"brightness": 50})
    await hass.async_block_till_done()
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)

    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_reconnect_resends_an_active_test_mode_without_navigating(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """A held synthetic mode survives disconnect and reconnects without navigating."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_library(
        _library(paired_panel.entry_id, _screen(modes=_modes()))
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    result = await manager.async_test_mode(
        paired_panel,
        "home",
        "media",
        hold=300,
    )
    assert result["pushed"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    # A test activation is a real activation, so it brings the screen forward.
    assert message["navigate"] == "home"
    controller = manager._dynamics[paired_panel.entry_id]

    await conn.close()
    await hass.async_block_till_done()
    assert manager._dynamics[paired_panel.entry_id] is controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    assert "navigate" not in message
    assert manager._dynamics[paired_panel.entry_id] is controller

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_rebuild_removing_the_active_rule_sends_a_default_reset(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """A rebuilt runtime resets a screen that used to be active."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media")],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    controller = manager._dynamics[paired_panel.entry_id]

    # The rule is gone but the state is still "on": the rebuilt runtime has
    # no active mode, so it must explicitly reset the previously active screen.
    await manager.async_save_library(
        _library(paired_panel.entry_id, _screen(modes=_modes()))
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"] == {
        "mode": "default",
        "transition_ms": const.DEFAULT_MODE_TRANSITION_MS,
        "cards": [],
    }
    assert manager._dynamics[paired_panel.entry_id] is not controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_reset_layout_disables_dynamics_until_a_new_layout(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """An explicit reset drops the runtime and reconnects without a snapshot."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media")],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    assert await conn.next_message_of_type(const.TYPE_PRESENTATION) is not None
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    assert await manager.async_reset_layout(paired_panel) is True
    assert paired_panel.entry_id not in manager.dynamics_state()

    await conn.close()
    await hass.async_block_till_done()
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)
    assert paired_panel.entry_id not in manager.dynamics_state()
    await conn.close()


async def test_metadata_save_keeps_test_mode_and_mode_rect_rebuild_updates_it(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Metadata preserves a transient mode; a rect change rebuilds and resets it."""
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_library(
        _library(paired_panel.entry_id, _screen(modes=_modes()))
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    result = await manager.async_test_mode(
        paired_panel,
        "home",
        "media",
        hold=0,
    )
    assert result["pushed"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    controller = manager._dynamics[paired_panel.entry_id]

    # Metadata-only save: same signature, so the test activation survives.
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                instances=[
                    _card("card_lights", title="Kitchen lights"),
                    _card("card_media", x=364),
                ],
                modes=_modes(),
            ),
        )
    )
    assert manager._dynamics[paired_panel.entry_id] is controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    assert "navigate" not in message

    # A mode rect changes: the runtime is rebuilt, the transient test rule is
    # gone, and the previously active screen gets an explicit default reset.
    rect_modes = _modes()
    rect_modes["media"]["cards"]["card_lights"]["y"] = 120
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                instances=[
                    _card("card_lights", title="Kitchen lights"),
                    _card("card_media", x=364),
                ],
                modes=rect_modes,
            ),
        )
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    cards = {card["id"]: card for card in message["presentations"]["home"]["cards"]}
    assert cards["card_lights"]["y"] == 120
    assert manager._dynamics[paired_panel.entry_id] is not controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


# ---------------------------------------------------------------------------
# 15. Snapshot restore, reassignment, held edges, and revision.
# ---------------------------------------------------------------------------


async def test_offline_library_save_keeps_a_dismissed_level_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Saves made while offline keep the runtime and its suppression."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await conn.next_message_of_type(const.TYPE_PRESENTATION)
    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None and response["success"] is True
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    controller = manager._dynamics[paired_panel.entry_id]

    await conn.close()
    await hass.async_block_till_done()
    assert manager._dynamics[paired_panel.entry_id] is controller

    # Metadata-only save while offline: same signature, controller reused.
    result = await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                instances=[
                    _card("card_lights", title="Kitchen lights"),
                    _card("card_media", x=364),
                ],
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert manager._dynamics[paired_panel.entry_id] is controller
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    # An unrelated mode change while offline rebuilds with a snapshot; the
    # suppression must still travel with it.
    rect_modes = _modes()
    rect_modes["media"]["cards"]["card_lights"]["y"] = 120
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                instances=[
                    _card("card_lights", title="Kitchen lights"),
                    _card("card_media", x=364),
                ],
                modes=rect_modes,
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )
    assert paired_panel.entry_id in manager._dynamics
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await _assert_no_message_of_type(conn, const.TYPE_PRESENTATION)
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_display_reassignment_rebuilds_with_the_new_scoped_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Reassigning the panel from A to B applies B's display-scoped rule."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.alpha", "on")
    hass.states.async_set("light.beta", "on")
    screen = _screen(
        modes=_modes(),
        rules=[
            _state_rule(
                "rule_a",
                "media",
                entity="light.alpha",
                displays=["a"],
            ),
            _state_rule(
                "rule_b",
                "wide",
                entity="light.beta",
                displays=["b"],
            ),
        ],
    )
    await manager.async_save_library(
        _library_assigned(paired_panel.entry_id, screen, "a")
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    first = manager._dynamics[paired_panel.entry_id]
    assert first._display_id == "a"

    await manager.async_save_library(
        _library_assigned(paired_panel.entry_id, screen, "b")
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "wide"
    rebuilt = manager._dynamics[paired_panel.entry_id]
    assert rebuilt is not first
    assert rebuilt._display_id == "b"
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "wide"}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_dismissed_level_rule_edited_to_held_rule_can_activate(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """Suppression does not stick when a dismissed rule becomes edge-triggered."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    await conn.next_message_of_type(const.TYPE_PRESENTATION)
    response = await conn.send(
        const.TYPE_DISMISS,
        screen="home",
        mode="media",
    )
    assert response is not None and response["success"] is True
    assert manager.dynamics_state()[paired_panel.entry_id] == {}
    first = manager._dynamics[paired_panel.entry_id]

    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", hold=30, dismissible=True)],
            ),
        )
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    rebuilt = manager._dynamics[paired_panel.entry_id]
    assert rebuilt is not first
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}
    suppressed = rebuilt.snapshot()["suppressed"]
    assert ("home", "lights") not in suppressed

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_active_hold_remaining_is_restored_across_a_rebuild(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
    monotonic: _Monotonic,
) -> None:
    """A rebuilt held edge keeps the time left, not the full original hold."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "off")
    rule = {
        "id": "motion",
        "mode": "media",
        "hold": 100,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
        },
    }
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(modes=_modes(), rules=[rule]),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    first = manager._dynamics[paired_panel.entry_id]

    monotonic.advance(40)
    rect_modes = _modes()
    rect_modes["media"]["cards"]["card_lights"]["y"] = 120
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(modes=rect_modes, rules=[rule]),
        )
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "media"
    rebuilt = manager._dynamics[paired_panel.entry_id]
    assert rebuilt is not first
    transient = rebuilt.snapshot()["transient"]
    edge = next(item for item in transient if item.get("kind") == "edge")
    assert edge["active"] is True
    assert edge["remaining"] == 60
    assert manager.dynamics_state()[paired_panel.entry_id] == {"home": "media"}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_expired_hold_does_not_reactivate_across_a_rebuild(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
    monotonic: _Monotonic,
) -> None:
    """An expired held edge does not look like a fresh match after a rebuild."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "off")
    rule = {
        "id": "motion",
        "mode": "media",
        "hold": 10,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
        },
    }
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(modes=_modes(), rules=[rule]),
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    await conn.next_message_of_type(const.TYPE_PRESENTATION)
    first = manager._dynamics[paired_panel.entry_id]

    monotonic.advance(11)
    rect_modes = _modes()
    rect_modes["media"]["cards"]["card_lights"]["y"] = 120
    await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(modes=rect_modes, rules=[rule]),
        )
    )
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["presentations"]["home"]["mode"] == "default"
    rebuilt = manager._dynamics[paired_panel.entry_id]
    assert rebuilt is not first
    assert manager.dynamics_state()[paired_panel.entry_id] == {}

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()


async def test_new_edge_while_active_restarts_the_hold(
    hass: HomeAssistant,
    monotonic: _Monotonic,
) -> None:
    """A false->true edge during an active hold restarts the full hold."""
    hass.states.async_set("light.kitchen", "off")
    sent: list[dict[str, Any]] = []
    rule = {
        "id": "motion",
        "mode": "media",
        "hold": 100,
        "when": {
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
        },
    }
    controller = _controller(
        hass,
        {"home": _screen(modes=_modes(), rules=[rule])},
        sent,
    )
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert controller.active_modes() == {"home": "media"}

    monotonic.advance(40)
    edge = next(
        item
        for item in controller.snapshot()["transient"]
        if item.get("kind") == "edge"
    )
    assert edge["remaining"] == 60

    hass.states.async_set("light.kitchen", "off")
    await hass.async_block_till_done()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    edge = next(
        item
        for item in controller.snapshot()["transient"]
        if item.get("kind") == "edge"
    )
    assert edge["remaining"] == 100
    assert controller.active_modes() == {"home": "media"}
    controller.stop()


async def test_resend_uses_the_new_library_revision(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity: Any,
    connect_panel: Any,
) -> None:
    """A metadata-only save that reuses the controller emits the new revision."""
    manager: SessionManager = hass.data[const.DOMAIN]
    hass.states.async_set("light.kitchen", "on")
    first_save = await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )
    first_revision = first_save["library"]["revision"]

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    assert (await _hello(conn, panel_identity.device_id))["success"] is True
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["revision"] == first_revision
    controller = manager._dynamics[paired_panel.entry_id]

    second_save = await manager.async_save_library(
        _library(
            paired_panel.entry_id,
            _screen(
                instances=[
                    _card("card_lights", title="Kitchen lights"),
                    _card("card_media", x=364),
                ],
                modes=_modes(),
                rules=[_state_rule("lights", "media", dismissible=True)],
            ),
        )
    )
    second_revision = second_save["library"]["revision"]
    assert second_revision == first_revision + 1
    assert manager._dynamics[paired_panel.entry_id] is controller
    message = await conn.next_message_of_type(const.TYPE_PRESENTATION)
    assert message is not None
    assert message["revision"] == second_revision
    assert message["revision"] != first_revision

    manager.unload_dynamics(paired_panel.entry_id)
    await conn.close()
