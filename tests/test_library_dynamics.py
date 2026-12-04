"""Adversarial tests for library schema 3 screen modes and rules."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import const, layout, library
from custom_components.habi_panel.registry import load_registry


def _card(
    card_id: str = "card_lights",
    *,
    x: int = 24,
    y: int = 196,
    w: int = 320,
    h: int = 148,
    **extra: Any,
) -> dict[str, Any]:
    card: dict[str, Any] = {
        "component": "main_light_card",
        "id": card_id,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
    }
    card.update(extra)
    return card


def _global(
    screen_id: str,
    instances: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    screen: dict[str, Any] = {
        "id": screen_id,
        "scope": const.SCREEN_SCOPE_GLOBAL,
        "instances": instances or [],
    }
    screen.update(extra)
    return screen


def _library(
    *,
    screens: list[dict[str, Any]] | None = None,
    displays: dict[str, Any] | None = None,
    revision: int = 0,
) -> dict[str, Any]:
    return {
        "schema_version": 3,
        "revision": revision,
        "screens": [_global("home")] if screens is None else screens,
        "displays": displays or {},
    }


def _display(
    display_id: str = "living_room",
    order: list[str] | None = None,
    *,
    name: str = "Living Room",
    panel_entry_id: str | None = None,
    home: str | None = None,
    return_after: int = const.DEFAULT_RETURN_AFTER,
    header: dict[str, Any] | None = None,
) -> dict[str, Any]:
    order = order or ["home"]
    return {
        "id": display_id,
        "name": name,
        "panel_entry_id": panel_entry_id,
        "order": order,
        "home": home or order[0],
        "return_after": return_after,
        "header": header if header is not None else {"enabled": True},
    }


def _modes(override: dict[str, Any]) -> dict[str, Any]:
    return {"media": {"cards": {"card_lights": override}}}


def _rule(
    rule_id: str = "rule_one",
    mode: str = "media",
    when: dict[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": rule_id,
        "mode": mode,
        "when": {"type": "manual"} if when is None else when,
    }
    rule.update(extra)
    return rule


def _dynamic_screen(
    *,
    modes: dict[str, Any] | None = None,
    rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    screen = _global("home", [_card()])
    if modes is not None:
        screen["modes"] = modes
    if rules is not None:
        screen["rules"] = rules
    return screen


def _dynamic_source() -> dict[str, Any]:
    return _global(
        "home",
        [_card("card_lights"), _card("card_media", x=364)],
        modes={
            "media": {
                "cards": {
                    "card_lights": {"x": 24, "y": 100},
                    "card_media": {"visible": False},
                }
            }
        },
        rules=[
            _rule(
                "media_playing",
                when={
                    "type": "state",
                    "entity": "media_player.living_room",
                    "to": "playing",
                },
            )
        ],
    )


def _validate(
    screen: dict[str, Any],
    *,
    displays: dict[str, Any] | None = None,
    entry_ids: set[str] | None = None,
) -> None:
    library.validate_library(
        _library(screens=[screen], displays=displays),
        load_registry(),
        entry_ids,
    )


# ---------------------------------------------------------------------------
# Modes.
# ---------------------------------------------------------------------------


def test_valid_screen_with_mode_and_rule_validates() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"x": 24, "y": 100}),
            rules=[_rule()],
        )
    )


def test_mode_with_only_visibility_override_is_valid() -> None:
    _validate(_dynamic_screen(modes=_modes({"visible": False})))


@pytest.mark.parametrize(
    "override",
    [{"x": 24}, {"y": 100}, {"w": 320}, {"h": 148}, {"visible": True}],
)
def test_mode_partial_override_merges_with_the_base_rect(
    override: dict[str, Any],
) -> None:
    _validate(_dynamic_screen(modes=_modes(override)))


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"x": 500}, "does not fit"),
        ({"y": 700}, "does not fit"),
        ({"w": 319}, "outside 320x120"),
        ({"h": 119}, "outside 320x120"),
        ({"w": 673}, "outside 320x120"),
        ({"h": 245}, "outside 320x120"),
    ],
)
def test_mode_override_must_fit_the_panel_and_component_size(
    override: dict[str, Any], message: str
) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(_dynamic_screen(modes=_modes(override)))


@pytest.mark.parametrize(
    ("modes", "message"),
    [
        (
            {"media": {"cards": {"card_missing": {"x": 24}}}},
            "unknown card",
        ),
        (
            {"default": {"cards": {"card_lights": {"x": 24}}}},
            "reserved mode id",
        ),
        (
            {"Media": {"cards": {"card_lights": {"x": 24}}}},
            "lowercase letters",
        ),
        (
            {"bad-id": {"cards": {"card_lights": {"x": 24}}}},
            "lowercase letters",
        ),
        (
            {},
            "at least one mode",
        ),
        (
            {"media": {"cards": {}}},
            "expected a non-empty object",
        ),
        (
            {"media": {"transition_ms": 99, "cards": {"card_lights": {"x": 24}}}},
            "outside 100..2000",
        ),
        (
            {"media": {"transition_ms": 2001, "cards": {"card_lights": {"x": 24}}}},
            "outside 100..2000",
        ),
    ],
)
def test_invalid_modes_are_rejected(modes: dict[str, Any], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(_dynamic_screen(modes=modes))


# ---------------------------------------------------------------------------
# Rules and triggers.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        ([_rule(mode="missing")], "unknown mode"),
        ([_rule("duplicate"), _rule("duplicate")], "duplicate rule id"),
        ([{"id": "rule_one", "mode": "media"}], "expected an object"),
        ([_rule(when={"type": "sun"})], "expected one of"),
        (
            [_rule(when={"type": "state", "entity": "not-an-entity", "to": "on"})],
            "expected a Home Assistant entity id",
        ),
    ],
)
def test_invalid_rules_are_rejected(rules: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=rules,
            )
        )


def test_state_trigger_accepts_a_string_and_a_list() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[
                _rule(
                    "state_string",
                    when={
                        "type": "state",
                        "entity": "light.kitchen",
                        "to": "on",
                    },
                ),
                _rule(
                    "state_list",
                    when={
                        "type": "state",
                        "entity": "light.kitchen",
                        "to": ["on", "off"],
                        "from": "off",
                        "for": 5,
                    },
                    hold=30,
                ),
            ],
        )
    )


@pytest.mark.parametrize("hold", [None, 0])
def test_state_from_requires_a_positive_hold(hold: int | None) -> None:
    """``from`` is only meaningful for edge-triggered (held) state rules."""
    rule = _rule(
        when={
            "type": "state",
            "entity": "light.kitchen",
            "from": "off",
            "to": "on",
        },
    )
    if hold is not None:
        rule["hold"] = hold
    with pytest.raises(
        layout.LayoutError,
        match="requires a hold greater than 0",
    ):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[rule],
            )
        )


def test_state_from_is_valid_with_a_hold() -> None:
    """A held state rule may use ``from`` to define its edge."""
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[
                _rule(
                    when={
                        "type": "state",
                        "entity": "light.kitchen",
                        "from": "off",
                        "to": "on",
                    },
                    hold=30,
                )
            ],
        )
    )


@pytest.mark.parametrize(
    ("when", "message"),
    [
        (
            {"type": "state", "entity": "light.kitchen", "to": []},
            "expected a non-empty list",
        ),
        (
            {"type": "state", "entity": "light.kitchen", "to": ["on", "on"]},
            "duplicate states",
        ),
        (
            {
                "type": "state",
                "entity": "light.kitchen",
                "to": [
                    f"state{index}" for index in range(const.MAX_TRIGGER_STATES + 1)
                ],
            },
            "more than 8 states",
        ),
        (
            {"type": "state", "entity": "light.kitchen", "to": "on", "for": -1},
            "outside 0..3600",
        ),
        (
            {
                "type": "state",
                "entity": "light.kitchen",
                "to": "on",
                "for": const.MAX_RULE_FOR + 1,
            },
            "outside 0..3600",
        ),
    ],
)
def test_state_trigger_field_bounds(when: dict[str, Any], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(when=when)],
            )
        )


def test_numeric_trigger_accepts_above_or_below() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[
                _rule(
                    "above",
                    when={"type": "numeric", "entity": "sensor.temp", "above": 10},
                ),
                _rule(
                    "below",
                    when={"type": "numeric", "entity": "sensor.temp", "below": 30},
                ),
                _rule(
                    "range",
                    when={
                        "type": "numeric",
                        "entity": "sensor.temp",
                        "above": 10,
                        "below": 30,
                        "for": 60,
                    },
                ),
            ],
        )
    )


@pytest.mark.parametrize(
    ("when", "message"),
    [
        (
            {"type": "numeric", "entity": "sensor.temp"},
            "at least one of",
        ),
        (
            {
                "type": "numeric",
                "entity": "sensor.temp",
                "above": 10,
                "below": 10,
            },
            "must be less than",
        ),
        (
            {
                "type": "numeric",
                "entity": "sensor.temp",
                "above": 20,
                "below": 10,
            },
            "must be less than",
        ),
        (
            {
                "type": "numeric",
                "entity": "sensor.temp",
                "above": float("nan"),
            },
            "finite",
        ),
        (
            {
                "type": "numeric",
                "entity": "sensor.temp",
                "below": float("inf"),
            },
            "finite",
        ),
    ],
)
def test_numeric_trigger_field_bounds(when: dict[str, Any], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(when=when)],
            )
        )


def test_numeric_trigger_rejects_an_integer_beyond_float_range() -> None:
    with pytest.raises(layout.LayoutError, match="finite"):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[
                    _rule(
                        when={
                            "type": "numeric",
                            "entity": "sensor.temp",
                            "above": 10**400,
                        }
                    )
                ],
            )
        )


def test_time_trigger_accepts_a_time_and_weekdays() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[
                _rule(
                    when={
                        "type": "time",
                        "at": "07:30",
                        "days": ["mon", "fri"],
                    }
                )
            ],
        )
    )


@pytest.mark.parametrize(
    ("when", "message"),
    [
        ({"type": "time", "at": "24:00"}, "24-hour time"),
        ({"type": "time", "at": "07:60"}, "24-hour time"),
        ({"type": "time", "at": "7:30"}, "24-hour time"),
        (
            {"type": "time", "at": "07:30", "days": ["monday"]},
            "expected one of",
        ),
        ({"type": "time", "at": "07:30", "days": []}, "non-empty list"),
        (
            {"type": "time", "at": "07:30", "days": ["mon", "mon"]},
            "duplicate day",
        ),
    ],
)
def test_time_trigger_field_bounds(when: dict[str, Any], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(when=when)],
            )
        )


def test_event_trigger_accepts_an_event_type() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[_rule(when={"type": "event", "event": "media_player.playing"})],
        )
    )


@pytest.mark.parametrize(
    ("when", "message"),
    [
        ({"type": "event", "event": ""}, "non-empty string"),
        (
            {"type": "event", "event": "e" * (const.MAX_EVENT_TYPE + 1)},
            "longer than 64",
        ),
    ],
)
def test_event_trigger_field_bounds(when: dict[str, Any], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(when=when)],
            )
        )


def test_manual_trigger_accepts_type_only() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[_rule(when={"type": "manual"})],
        )
    )


def test_manual_trigger_rejects_extra_keys() -> None:
    with pytest.raises(layout.LayoutError, match="unknown keys"):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(when={"type": "manual", "entity": "light.kitchen"})],
            )
        )


# ---------------------------------------------------------------------------
# Rule display scoping.
# ---------------------------------------------------------------------------


def test_rule_displays_accepts_a_known_display() -> None:
    _validate(
        _dynamic_screen(
            modes=_modes({"visible": False}),
            rules=[_rule(displays=["living_room"])],
        ),
        displays={"living_room": _display("living_room", ["home"])},
    )


@pytest.mark.parametrize(
    ("displays", "message"),
    [
        (["kitchen"], "unknown display"),
        (["living_room", "living_room"], "duplicate display"),
    ],
)
def test_rule_displays_must_name_known_unique_displays(
    displays: list[str], message: str
) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        _validate(
            _dynamic_screen(
                modes=_modes({"visible": False}),
                rules=[_rule(displays=displays)],
            ),
            displays={"living_room": _display("living_room", ["home"])},
        )


# ---------------------------------------------------------------------------
# Panel documents never carry the dynamic keys.
# ---------------------------------------------------------------------------


def test_assemble_document_strips_modes_and_rules() -> None:
    screen = _dynamic_screen(
        modes=_modes({"x": 24, "y": 100}),
        rules=[_rule()],
    )
    library_document = _library(
        screens=[screen],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id="entry-one",
            )
        },
    )
    library.validate_library(library_document, load_registry(), {"entry-one"})

    document = library.assemble_document(
        library_document,
        "living_room",
        "device-one",
        4,
    )

    assembled = document["screens"][0]
    assert "modes" not in assembled
    assert "rules" not in assembled
    assert document["device"] == "device-one"
    layout.validate_document(document, load_registry(), "device-one")

    # The stored library keeps the dynamic keys; assembly only strips its copy.
    assert "modes" in library_document["screens"][0]
    assert "rules" in library_document["screens"][0]


# ---------------------------------------------------------------------------
# Migration.
# ---------------------------------------------------------------------------


def test_migrate_v2_library_marks_schema_three_and_preserves_content() -> None:
    stored = {
        "schema_version": 2,
        "revision": 9,
        "screens": [
            _global("home", [_card()]),
            _global("rooms"),
        ],
        "displays": {
            "living_room": _display(
                "living_room",
                ["home", "rooms"],
                panel_entry_id="entry-one",
            )
        },
    }

    migrated = library.migrate_v2_library(stored)

    assert migrated["schema_version"] == 3
    assert migrated["revision"] == 9
    assert migrated["screens"] == stored["screens"]
    assert migrated["displays"] == stored["displays"]
    assert migrated is not stored
    assert stored["schema_version"] == 2
    library.validate_library(migrated, load_registry(), {"entry-one"})


async def test_manager_migrates_and_saves_a_stored_v2_library(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = hass.data[const.DOMAIN]
    stored = {
        "schema_version": 2,
        "revision": 7,
        "screens": [_global("home", [_card()])],
        "displays": {
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id=paired_panel.entry_id,
            )
        },
    }
    await manager.library_store.async_save(stored)

    result = await manager.async_get_library()

    assert result["library"]["schema_version"] == 3
    assert result["library"]["screens"] == stored["screens"]
    assert result["library"]["displays"] == stored["displays"]

    persisted = await manager.library_store.async_load()
    assert persisted is not None
    assert persisted["schema_version"] == 3
    assert persisted["screens"] == stored["screens"]
    assert persisted["displays"] == stored["displays"]


# ---------------------------------------------------------------------------
# Cloning screens.
# ---------------------------------------------------------------------------


def _assert_clone_remaps_modes(
    source: dict[str, Any],
    clone: dict[str, Any],
) -> None:
    mapping = {
        old["id"]: new["id"]
        for old, new in zip(source["instances"], clone["instances"], strict=True)
    }
    assert mapping["card_lights"] != "card_lights"
    assert mapping["card_media"] != "card_media"
    assert set(clone["modes"]["media"]["cards"]) == set(mapping.values())
    assert clone["rules"] == source["rules"]


def test_tailor_clones_modes_and_remaps_mode_card_ids() -> None:
    source = _dynamic_source()
    library_document = _library(
        screens=[source],
        displays={"living_room": _display("living_room", ["home"])},
    )

    updated, new_id = library.tailor_screen(
        library_document,
        "living_room",
        "home",
    )

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    _assert_clone_remaps_modes(source, clone)
    assert updated["displays"]["living_room"]["order"] == [new_id]
    library.validate_library(updated, load_registry())

    # The source screen and the caller's library are untouched.
    assert set(source["modes"]["media"]["cards"]) == {"card_lights", "card_media"}
    assert library_document["screens"][0]["instances"][0]["id"] == "card_lights"


def test_duplicate_clones_modes_and_remaps_mode_card_ids() -> None:
    source = _dynamic_source()
    library_document = _library(
        screens=[source],
        displays={"living_room": _display("living_room", ["home"])},
    )

    updated, new_id = library.duplicate_screen(library_document, "home")

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    _assert_clone_remaps_modes(source, clone)
    assert clone["scope"] == const.SCREEN_SCOPE_GLOBAL
    library.validate_library(updated, load_registry())

    assert set(source["modes"]["media"]["cards"]) == {"card_lights", "card_media"}


def _display_scoped_rules() -> list[dict[str, Any]]:
    return [
        _rule("scope_b", displays=["bedroom"]),
        _rule("unscoped"),
        _rule("scope_a", displays=["living_room"]),
    ]


def _two_display_library(screen: dict[str, Any]) -> dict[str, Any]:
    return _library(
        screens=[screen],
        displays={
            "living_room": _display("living_room", ["home"]),
            "bedroom": _display("bedroom", ["home"], name="Bedroom"),
        },
    )


def test_tailor_drops_rules_scoped_away_from_the_owner() -> None:
    source = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=_display_scoped_rules(),
    )
    library_document = _two_display_library(source)

    updated, new_id = library.tailor_screen(
        library_document,
        "living_room",
        "home",
    )

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert {rule["id"] for rule in clone["rules"]} == {"unscoped", "scope_a"}
    assert {rule["id"] for rule in source["rules"]} == {
        "scope_b",
        "unscoped",
        "scope_a",
    }
    library.validate_library(updated, load_registry())


def test_duplicate_to_a_local_display_drops_rules_scoped_elsewhere() -> None:
    source = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=_display_scoped_rules(),
    )
    library_document = _two_display_library(source)

    updated, new_id = library.duplicate_screen(
        library_document,
        "home",
        const.SCREEN_SCOPE_LOCAL,
        "living_room",
    )

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert clone["owner_display_id"] == "living_room"
    assert {rule["id"] for rule in clone["rules"]} == {"unscoped", "scope_a"}
    library.validate_library(updated, load_registry())


def test_duplicate_to_global_keeps_display_scoped_rules() -> None:
    source = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=_display_scoped_rules(),
    )
    library_document = _two_display_library(source)

    updated, new_id = library.duplicate_screen(library_document, "home")

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert clone["rules"] == source["rules"]
    assert {rule["id"] for rule in clone["rules"]} == {
        "scope_b",
        "unscoped",
        "scope_a",
    }
    library.validate_library(updated, load_registry())


# ---------------------------------------------------------------------------
# Pruning rules when a display disappears.
# ---------------------------------------------------------------------------


def test_archive_display_screens_drops_a_rule_scoped_only_to_it() -> None:
    screen = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=[_rule("kitchen_only", displays=["kitchen"])],
    )
    library_document = _library(
        screens=[screen],
        displays={
            "kitchen": _display("kitchen", ["home"], name="Kitchen"),
            "living_room": _display("living_room", ["home"]),
        },
    )

    updated = library.archive_display_screens(library_document, "kitchen")

    saved = next(screen for screen in updated["screens"] if screen["id"] == "home")
    assert "rules" not in saved
    assert "kitchen" not in updated["displays"]
    library.validate_library(updated, load_registry())


def test_archive_display_screens_narrows_a_shared_rule_scope() -> None:
    screen = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=[
            _rule("shared", displays=["kitchen", "living_room"]),
            _rule("unscoped"),
        ],
    )
    library_document = _library(
        screens=[screen],
        displays={
            "kitchen": _display("kitchen", ["home"], name="Kitchen"),
            "living_room": _display("living_room", ["home"]),
        },
    )

    updated = library.archive_display_screens(library_document, "kitchen")

    saved = next(screen for screen in updated["screens"] if screen["id"] == "home")
    rules = {rule["id"]: rule for rule in saved["rules"]}
    assert rules["shared"]["displays"] == ["living_room"]
    assert "displays" not in rules["unscoped"]
    library.validate_library(updated, load_registry())


def test_archive_display_screens_is_idempotent() -> None:
    screen = _dynamic_screen(
        modes=_modes({"visible": False}),
        rules=[_rule("kitchen_only", displays=["kitchen"])],
    )
    library_document = _library(
        screens=[screen],
        displays={
            "kitchen": _display("kitchen", ["home"], name="Kitchen"),
            "living_room": _display("living_room", ["home"]),
        },
    )

    updated = library.archive_display_screens(library_document, "kitchen")
    again = library.archive_display_screens(updated, "kitchen")

    assert again == updated


def test_delete_screen_removes_an_empty_display_and_prunes_its_rule() -> None:
    single = _global("kitchen_home", [_card()])
    scoped = _global(
        "shared",
        [_card()],
        modes=_modes({"visible": False}),
        rules=[_rule("kitchen_only", displays=["kitchen"])],
    )
    library_document = _library(
        screens=[single, scoped],
        displays={
            "kitchen": _display("kitchen", ["kitchen_home"], name="Kitchen"),
            "living_room": _display("living_room", ["shared"]),
        },
    )

    updated = library.delete_screen(library_document, "kitchen_home")

    assert "kitchen" not in updated["displays"]
    saved = next(screen for screen in updated["screens"] if screen["id"] == "shared")
    assert "rules" not in saved
    library.validate_library(updated, load_registry())


# ---------------------------------------------------------------------------
# Persistence round-trip.
# ---------------------------------------------------------------------------


async def test_save_library_roundtrips_modes_and_rules(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = hass.data[const.DOMAIN]
    source = _dynamic_source()
    library_document = _library(
        screens=[source],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id=paired_panel.entry_id,
            )
        },
    )

    await manager.async_save_library(library_document)

    result = await manager.async_get_library()
    saved = next(
        screen for screen in result["library"]["screens"] if screen["id"] == "home"
    )
    assert saved["modes"] == source["modes"]
    assert saved["rules"] == source["rules"]

    persisted = await manager.library_store.async_load()
    assert persisted is not None
    stored = next(screen for screen in persisted["screens"] if screen["id"] == "home")
    assert stored["modes"] == source["modes"]
    assert stored["rules"] == source["rules"]
