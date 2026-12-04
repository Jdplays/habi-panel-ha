"""Independent audit tests for the screen library v2 contract.

These are written from ``docs/screen-library.md`` and
``/tmp/opencode/screen-library-contract.md`` rather than from the
implementation.  They intentionally exercise paths the primary test
modules do not: stored v1 migration with colliding names, closure
assembly with display-local links, tailor isolation, archive/promote
lifecycles, panel replacement, per-panel relay resolution, and the new
admin WebSocket commands.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import const, layout, library
from custom_components.habi_panel.registry import load_registry
from custom_components.habi_panel.session import SessionManager

# ---------------------------------------------------------------------------
# Builders (independent of the primary test modules).
# ---------------------------------------------------------------------------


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


def _local(
    screen_id: str,
    owner: str,
    instances: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    screen: dict[str, Any] = {
        "id": screen_id,
        "scope": const.SCREEN_SCOPE_LOCAL,
        "owner_display_id": owner,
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
    if screens is None:
        screens = [_global("home")]
    return {
        "schema_version": 2,
        "revision": revision,
        "screens": screens,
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


def _navigate(
    target: str,
    card_id: str,
    *,
    y: int = 196,
) -> dict[str, Any]:
    return {
        "component": "main_light_card",
        "id": card_id,
        "action": "navigate",
        "action_target": target,
        "x": 24,
        "y": y,
        "w": 320,
        "h": 148,
    }


def _relay_card(relay: int, card_id: str = "card_relay") -> dict[str, Any]:
    return {
        "component": "main_light_card",
        "id": card_id,
        "relay": relay,
        "action": "toggle",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
    }


def _manager(hass: HomeAssistant) -> SessionManager:
    return hass.data[const.DOMAIN]


def _relay_entity_id(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    relay: int,
) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "switch",
        const.DOMAIN,
        f"{entry.data[const.CONF_DEVICE_ID]}_relay_{relay}",
    )
    assert entity_id is not None
    return entity_id


def _validate(document: dict[str, Any], entry_ids: set[str] | None = None) -> None:
    library.validate_library(document, load_registry(), entry_ids)


# ---------------------------------------------------------------------------
# Migration from the stored v1 library.
# ---------------------------------------------------------------------------


def test_v1_migration_is_collision_safe_and_preserves_composition() -> None:
    """v1 stores displays by entry id; v2 needs slugged, unique display ids."""
    header = {"enabled": True, "title": "Kitchen", "widgets": {"clock": False}}
    stored = {
        "schema_version": 1,
        "revision": 7,
        "screens": [
            {"id": "home", "instances": []},
            {"id": "design_only", "instances": []},
        ],
        "displays": {
            "entry-a": {
                "order": ["home", "missing"],
                "home": "home",
                "return_after": 0,
                "header": header,
            },
            "entry-b": {
                "order": [],
                "home": "not-a-screen",
                "return_after": 10_000,
                "header": None,
            },
        },
    }

    migrated = library.migrate_v1_library(
        stored,
        {"entry-a": "Living Room", "entry-b": "Living Room"},
    )

    assert migrated["schema_version"] == 2
    assert migrated["revision"] == 7
    # Design-only screens survive; every screen was shared in v1.
    assert [screen["id"] for screen in migrated["screens"]] == [
        "home",
        "design_only",
    ]
    assert all(
        screen["scope"] == const.SCREEN_SCOPE_GLOBAL for screen in migrated["screens"]
    )

    # Same entry title -> deterministic numeric suffix, never a lost display.
    assert list(migrated["displays"]) == ["living_room", "living_room_2"]
    first = migrated["displays"]["living_room"]
    assert first["id"] == "living_room"
    assert first["name"] == "Living Room"
    assert first["panel_entry_id"] == "entry-a"
    assert first["order"] == ["home"]
    assert first["home"] == "home"
    assert first["return_after"] == 0
    assert first["header"] == header

    second = migrated["displays"]["living_room_2"]
    assert second["panel_entry_id"] == "entry-b"
    # An empty v1 carousel falls back to the shared screens.
    assert second["order"] == ["home", "design_only"]
    assert second["home"] == "home"
    assert second["return_after"] == const.DEFAULT_RETURN_AFTER
    assert second["header"] == library.default_header()

    _validate(migrated, {"entry-a", "entry-b"})


def test_panel_document_migration_uses_titles_and_dedupes_ids() -> None:
    """Two panels with the same title and reused screen/card ids merge safely."""
    first = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-one",
        "screens": [
            {
                "id": "home",
                "instances": [_navigate("rooms", "card_home")],
            },
            {"id": "rooms", "instances": []},
        ],
        "display": {
            "order": ["home", "rooms"],
            "home": "rooms",
            "return_after": 12,
        },
    }
    second = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-two",
        "screens": [
            # The same screen id as the first panel: the first copy wins.
            {
                "id": "home",
                "instances": [_navigate("lights", "card_other")],
            },
            # A reused card id on a different screen must be repaired.
            {
                "id": "lights",
                "instances": [_navigate("home", "card_home")],
            },
        ],
        "display": {
            "order": ["lights", "home"],
            "home": "lights",
            "return_after": 0,
        },
    }

    migrated = library.migrate_from_panel_documents(
        {"entry-one": first, "entry-two": second},
        entry_names={"entry-one": "Panel", "entry-two": "Panel"},
    )

    assert list(migrated["displays"]) == ["panel", "panel_2"]
    first_display = migrated["displays"]["panel"]
    assert first_display["name"] == "Panel"
    assert first_display["panel_entry_id"] == "entry-one"
    assert first_display["order"] == ["home", "rooms"]
    assert first_display["home"] == "rooms"
    assert first_display["return_after"] == 12

    second_display = migrated["displays"]["panel_2"]
    assert second_display["name"] == "Panel"
    assert second_display["panel_entry_id"] == "entry-two"
    assert second_display["order"] == ["lights", "home"]
    assert second_display["home"] == "lights"
    assert second_display["return_after"] == 0

    # Screens are merged once, in first-document discovery order.
    assert [screen["id"] for screen in migrated["screens"]] == [
        "home",
        "rooms",
        "lights",
    ]
    home = migrated["screens"][0]
    assert home["instances"][0]["id"] == "card_home"
    assert all(
        screen["scope"] == const.SCREEN_SCOPE_GLOBAL for screen in migrated["screens"]
    )

    cards = [
        instance["id"]
        for screen in migrated["screens"]
        for instance in screen["instances"]
    ]
    assert len(cards) == len(set(cards))
    assert "card_home" in cards and cards.count("card_home") == 1

    _validate(migrated, {"entry-one", "entry-two"})


async def test_v1_migration_nulls_a_stale_panel_assignment(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    """A v1 display whose old entry no longer exists becomes unassigned."""
    manager = _manager(hass)
    stored = {
        "schema_version": 1,
        "revision": 3,
        "screens": [{"id": "home", "instances": []}],
        "displays": {
            "gone-entry": {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            },
            paired_panel.entry_id: {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            },
        },
    }
    await manager.library_store.async_save(stored)

    result = await manager.async_get_library()

    displays = result["library"]["displays"]
    stale = next(
        display for display in displays.values() if display["name"] == "gone-entry"
    )
    live = next(
        display
        for display in displays.values()
        if display["panel_entry_id"] == paired_panel.entry_id
    )
    assert stale["panel_entry_id"] is None
    assert live["panel_entry_id"] == paired_panel.entry_id
    _validate(result["library"], {paired_panel.entry_id})

    persisted = await manager.library_store.async_load()
    persisted_stale = next(
        display
        for display in persisted["displays"].values()
        if display["name"] == "gone-entry"
    )
    assert persisted_stale["panel_entry_id"] is None


# ---------------------------------------------------------------------------
# Scope, owner, archive, and navigation validation.
# ---------------------------------------------------------------------------


async def test_ws_library_save_rejects_scope_violations(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    """Scope errors surface as validation failures and persist nothing."""
    client = await hass_ws_client(hass)
    manager = _manager(hass)

    global_to_local = _library(
        screens=[
            _global("home", [_navigate("bedroom_alarm", "card_home")]),
            _local("bedroom_alarm", "bedroom"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_SAVE,
            "library": global_to_local,
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert (
        "global screens may only navigate to global screens"
        in (response["error"]["message"])
    )

    local_to_other = _library(
        screens=[
            _local("bedroom_home", "bedroom", [_navigate("kitchen_alarm", "card")]),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={"bedroom": _display("bedroom", ["bedroom_home"], name="Bedroom")},
    )
    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_LIBRARY_SAVE,
            "library": local_to_other,
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert "owned by another display" in response["error"]["message"]

    assert await manager.library_store.async_load() is None


def test_archived_screen_navigation_is_not_validated() -> None:
    """Archived screens are read-only, so their own nav targets are skipped."""
    document = _library(
        screens=[
            _global("home"),
            _local(
                "old_alarm",
                "kitchen",
                [_navigate("living_media", "card_old")],
                archived=True,
                archived_from="Kitchen",
            ),
            _local("living_media", "living_room"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "living_media"],
            )
        },
    )

    # A live local screen may not target another display's local screen,
    # but the same target is irrelevant while the source is archived.
    _validate(document)


def test_archived_provenance_is_only_valid_on_archived_local_screens() -> None:
    document = _library(
        screens=[_local("home_local", "living_room", archived_from="Kitchen")],
    )

    with pytest.raises(layout.LayoutError, match="only valid on an archived"):
        _validate(document)


@pytest.mark.parametrize("field", ["order", "home", "return_after"])
def test_null_required_display_fields_are_rejected(field: str) -> None:
    """Required display fields must be their typed value, not JSON null.

    Regression for the earlier behavior where a null ``order`` crashed
    validation with ``TypeError`` and null ``home``/``return_after`` were
    silently defaulted and persisted.
    """
    display = _display("living_room", ["home"])
    display[field] = None

    with pytest.raises(layout.LayoutError, match=field):
        _validate(_library(displays={"living_room": display}))


async def test_ws_library_save_reports_null_order_as_invalid_format(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    """A malformed display is a validation error, not an unknown crash.

    Regression for the earlier ``TypeError`` inside validation, which made
    the WS layer report ``unknown_error`` instead of ``invalid_format``.
    """
    display = {
        "id": "living_room",
        "name": "Living Room",
        "panel_entry_id": None,
        "order": None,
        "home": "home",
        "return_after": 30,
        "header": {"enabled": True},
    }
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_SAVE,
            "library": _library(displays={"living_room": display}),
        }
    )
    response = await client.receive_json()

    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert "order" in response["error"]["message"]
    assert await _manager(hass).library_store.async_load() is None


def test_unhashable_scope_is_rejected_without_crashing() -> None:
    """Scope validation must not let an unhashable value escape as TypeError.

    Regression: ``scope not in SCOPES`` used to raise ``TypeError`` for a
    JSON array/object scope, which the WS layer turned into
    ``unknown_error``.
    """
    screen = _global("home")
    screen["scope"] = []

    with pytest.raises(layout.LayoutError, match="scope"):
        _validate(_library(screens=[screen]))


def test_unhashable_popup_is_rejected_without_crashing() -> None:
    """Card validation must reject a non-string popup, not raise TypeError."""
    document = _library(
        screens=[
            _global(
                "home",
                [
                    {
                        "component": "heating_card",
                        "id": "card_heat",
                        "action": "popup",
                        "popup": [],
                        "popup_entity": "climate.living_room",
                        "x": 24,
                        "y": 364,
                        "w": 320,
                        "h": 240,
                    }
                ],
            )
        ],
    )

    with pytest.raises(layout.LayoutError, match="popup"):
        _validate(document)


def test_live_local_screen_requires_an_existing_owner_display() -> None:
    """A live local screen cannot outlive its logical display.

    Archived screens keep ``owner_display_id`` as provenance after deletion,
    but a non-archived local screen with no matching display is an orphan.
    """
    orphan = _library(
        screens=[
            _global("home"),
            _local("orphan", "missing_display"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    with pytest.raises(layout.LayoutError, match="unknown display"):
        _validate(orphan)

    archived = _library(
        screens=[
            _global("home"),
            _local(
                "old_alarm",
                "deleted_display",
                archived=True,
                archived_from="Deleted",
            ),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    _validate(archived)


async def test_save_rejects_omitting_a_display_with_live_locals(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    """Removing a display in a save payload must not orphan its live locals."""
    manager = _manager(hass)
    document = _library(
        screens=[
            _global("home"),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(layout.LayoutError, match="unknown display"):
        await manager.async_save_library(document)

    assert await manager.library_store.async_load() is None


@pytest.mark.parametrize(
    "display_id",
    ["Living Room", "LIVING", "living-room", "living.room", "living room"],
)
def test_display_ids_must_be_url_safe_slugs(display_id: str) -> None:
    display = _display(display_id, ["home"])

    with pytest.raises(layout.LayoutError, match="lowercase letters"):
        _validate(_library(displays={display_id: display}))

    # The same shape with a valid slug is accepted.
    _validate(_library(displays={"living_room_2": _display("living_room_2")}))


# ---------------------------------------------------------------------------
# Reachable-set closure and assembly.
# ---------------------------------------------------------------------------


def test_assembly_uses_order_plus_transitive_local_links_only() -> None:
    document = _library(
        screens=[
            _global("home"),
            _global("cameras"),
            _local("media", "living_room", [_navigate("lights", "card_media")]),
            _local("lights", "living_room", [_navigate("home", "card_lights")]),
            _local("bedroom_alarm", "bedroom"),
            _global("unused"),
            _local(
                "old_kitchen",
                "kitchen",
                archived=True,
                archived_from="Kitchen",
            ),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "media"],
                name="Living Room",
                return_after=0,
                header={"enabled": True, "title": "Living Room"},
            ),
            "bedroom": _display(
                "bedroom",
                ["home", "bedroom_alarm"],
                name="Bedroom",
            ),
        },
    )
    _validate(document)

    assembled = library.assemble_document(
        document,
        "living_room",
        "device-one",
        5,
    )

    # Carousel first, then BFS over navigate targets.
    assert [screen["id"] for screen in assembled["screens"]] == [
        "home",
        "media",
        "lights",
    ]
    sent = {screen["id"] for screen in assembled["screens"]}
    assert "unused" not in sent
    assert "bedroom_alarm" not in sent  # another display's local screen
    assert "old_kitchen" not in sent  # archived screen
    assert assembly_has_no_library_keys(assembled)
    assert assembled["display"] == {
        "order": ["home", "media"],
        "home": "home",
        "return_after": 0,
    }
    assert assembled["chrome"] == {"header": {"enabled": True, "title": "Living Room"}}
    layout.validate_document(assembled, load_registry(), "device-one")


def assembly_has_no_library_keys(assembled: dict[str, Any]) -> bool:
    for screen in assembled["screens"]:
        if {"scope", "owner_display_id", "archived", "archived_from"} & screen.keys():
            return False
        for instance in screen.get("instances", []):
            if "relay" in instance:
                return False
    return True


def test_assembly_drops_foreign_and_archived_carousel_entries() -> None:
    """An unvalidated order must still not leak screens into a panel document."""
    document = _library(
        screens=[
            _global("home"),
            _local("bedroom_alarm", "bedroom"),
            _local(
                "old_alarm",
                "kitchen",
                archived=True,
                archived_from="Kitchen",
            ),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "bedroom_alarm", "old_alarm"],
                home="bedroom_alarm",
            )
        },
    )

    assembled = library.assemble_document(
        document,
        "living_room",
        "device-one",
        1,
    )

    assert [screen["id"] for screen in assembled["screens"]] == ["home"]
    assert assembled["display"]["order"] == ["home"]
    # The original home was not emittable, so assembly picks a reachable one.
    assert assembled["display"]["home"] == "home"
    layout.validate_document(assembled, load_registry(), "device-one")


def test_assembly_rejects_a_display_with_no_reachable_carousel() -> None:
    document = _library(
        screens=[
            _global("home"),
            _local("bedroom_alarm", "bedroom"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["bedroom_alarm"],
            )
        },
    )

    with pytest.raises(layout.LayoutError, match="no reachable screens"):
        library.assemble_document(
            document,
            "living_room",
            "device-one",
            1,
        )


def test_assembly_terminates_on_navigation_cycles() -> None:
    document = _library(
        screens=[
            _global("home", [_navigate("rooms", "card_home")]),
            _global(
                "rooms",
                [
                    _navigate("home", "card_rooms_home"),
                    _navigate("cameras", "card_rooms_cams", y=364),
                ],
            ),
            _global("cameras"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    _validate(document)

    assembled = library.assemble_document(
        document,
        "living_room",
        "device-one",
        1,
    )

    assert [screen["id"] for screen in assembled["screens"]] == [
        "home",
        "rooms",
        "cameras",
    ]
    layout.validate_document(assembled, load_registry(), "device-one")


def test_reachable_cap_counts_linked_screens_and_allows_exactly_eight() -> None:
    eight = [_global(f"s{index}") for index in range(8)]
    eight[0]["instances"] = [_navigate("s7", "card_link")]
    exactly_eight = _library(
        screens=eight,
        displays={
            "living_room": _display(
                "living_room",
                [f"s{index}" for index in range(7)],
            )
        },
    )
    _validate(exactly_eight)

    nine = [_global(f"s{index}") for index in range(9)]
    nine[0]["instances"] = [_navigate("s7", "card_one")]
    nine[7]["instances"] = [_navigate("s8", "card_two")]
    over_cap = _library(
        screens=nine,
        displays={
            "living_room": _display(
                "living_room",
                [f"s{index}" for index in range(7)],
                name="Living Room",
            )
        },
    )
    with pytest.raises(
        layout.LayoutError,
        match=(
            'Display "Living Room" uses 9 screens including linked '
            r"screens; the panel limit is 8\."
        ),
    ):
        _validate(over_cap)


# ---------------------------------------------------------------------------
# Tailor.
# ---------------------------------------------------------------------------


def test_tailor_isolates_one_display_and_remaps_only_local_links() -> None:
    document = _library(
        screens=[
            _global(
                "home",
                [
                    _navigate("home", "card_home_self"),
                    _navigate("cameras", "card_home_cams", y=364),
                ],
            ),
            _global("cameras", [_navigate("home", "card_cams_home")]),
            _local(
                "living_room_media",
                "living_room",
                [_navigate("home", "card_lr_media")],
            ),
            _local(
                "bedroom_media",
                "bedroom",
                [_navigate("home", "card_bed_media")],
            ),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "living_room_media"],
                home="home",
            ),
            "bedroom": _display(
                "bedroom",
                ["home", "bedroom_media"],
                name="Bedroom",
                home="home",
            ),
        },
    )
    original_bedroom = copy.deepcopy(document["displays"]["bedroom"])

    updated, new_id = library.tailor_screen(document, "living_room", "home")

    assert new_id == "living_room_home"
    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert clone["scope"] == const.SCREEN_SCOPE_LOCAL
    assert clone["owner_display_id"] == "living_room"
    # Every card id is freshly generated for the local copy.
    clone_ids = [instance["id"] for instance in clone["instances"]]
    assert clone_ids == ["card_home_self_copy", "card_home_cams_copy"]
    assert clone["instances"][0]["action_target"] == new_id
    assert clone["instances"][1]["action_target"] == "cameras"

    living = updated["displays"]["living_room"]
    assert living["order"] == [new_id, "living_room_media"]
    assert living["home"] == new_id
    lr_media = next(
        screen for screen in updated["screens"] if screen["id"] == "living_room_media"
    )
    assert lr_media["instances"][0]["action_target"] == new_id

    # Global screens and the other display keep pointing at the global id.
    global_home = next(
        screen for screen in updated["screens"] if screen["id"] == "home"
    )
    assert global_home["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert global_home["instances"][0]["action_target"] == "home"
    cameras = next(screen for screen in updated["screens"] if screen["id"] == "cameras")
    assert cameras["instances"][0]["action_target"] == "home"
    bed_media = next(
        screen for screen in updated["screens"] if screen["id"] == "bedroom_media"
    )
    assert bed_media["instances"][0]["action_target"] == "home"
    assert updated["displays"]["bedroom"] == original_bedroom

    _validate(updated)


def test_tailor_generates_a_unique_screen_id() -> None:
    document = _library(
        screens=[
            _global("home"),
            _local("living_room_home", "living_room"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    updated, new_id = library.tailor_screen(document, "living_room", "home")

    assert new_id == "living_room_home_2"
    assert {screen["id"] for screen in updated["screens"]} == {
        "home",
        "living_room_home",
        new_id,
    }
    assert updated["displays"]["living_room"]["order"] == [new_id]
    _validate(updated)


def test_tailor_rejects_local_and_archived_screens() -> None:
    document = _library(
        screens=[
            _local("home_local", "living_room"),
            _local(
                "old_alarm",
                "living_room",
                archived=True,
                archived_from="Living Room",
            ),
        ],
        displays={"living_room": _display("living_room", ["home_local"])},
    )

    with pytest.raises(layout.LayoutError, match="only a global screen"):
        library.tailor_screen(document, "living_room", "home_local")
    with pytest.raises(layout.LayoutError, match="only a global screen"):
        library.tailor_screen(document, "living_room", "old_alarm")


# ---------------------------------------------------------------------------
# Archive, restore, and promote lifecycles.
# ---------------------------------------------------------------------------


async def test_reset_display_archives_locals_and_excludes_them_from_assembly(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local("kitchen_alarm", "kitchen"),
            ],
            displays={
                "living_room": _display("living_room", ["home"]),
                "kitchen": _display(
                    "kitchen",
                    ["home", "kitchen_alarm"],
                    name="Kitchen",
                ),
            },
        )
    )

    result = await manager.async_reset_library(display_id="kitchen")

    assert "kitchen" not in result["library"]["displays"]
    assert result["results"] == {}
    archived = next(
        screen
        for screen in result["library"]["screens"]
        if screen["id"] == "kitchen_alarm"
    )
    assert archived["archived"] is True
    assert archived["archived_from"] == "Kitchen"
    assert archived["owner_display_id"] == "kitchen"

    _validate(result["library"])
    assembled = library.assemble_document(
        result["library"],
        "living_room",
        "device-one",
        1,
    )
    assert [screen["id"] for screen in assembled["screens"]] == ["home"]

    persisted = await manager.async_get_library()
    assert any(
        screen["id"] == "kitchen_alarm" and screen["archived"] is True
        for screen in persisted["library"]["screens"]
    )


async def test_ws_reset_display_archives_and_resets_the_assigned_panel(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local("living_room_media", "living_room"),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home", "living_room_media"],
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is False

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_RESET,
            "display_id": "living_room",
        }
    )
    result = (await client.receive_json())["result"]

    assert result["library"]["displays"] == {}
    archived = next(
        screen
        for screen in result["library"]["screens"]
        if screen["id"] == "living_room_media"
    )
    assert archived["archived"] is True
    assert archived["archived_from"] == "Living Room"
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    assert await manager.async_get_layout(paired_panel) is None


async def test_restored_archived_screen_can_be_composed_and_assembled(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local(
                    "old_alarm",
                    "kitchen",
                    archived=True,
                    archived_from="Kitchen",
                ),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home"],
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )

    restored = await manager.async_restore_screen("old_alarm", "living_room")
    screen = next(
        screen
        for screen in restored["library"]["screens"]
        if screen["id"] == "old_alarm"
    )
    assert screen["scope"] == const.SCREEN_SCOPE_LOCAL
    assert screen["owner_display_id"] == "living_room"
    assert "archived" not in screen
    assert "archived_from" not in screen

    composed = copy.deepcopy(restored["library"])
    composed["displays"]["living_room"]["order"] = ["home", "old_alarm"]
    result = await manager.async_save_library(composed)

    stored = next(
        screen for screen in result["library"]["screens"] if screen["id"] == "old_alarm"
    )
    assert stored["scope"] == const.SCREEN_SCOPE_LOCAL

    document = await manager.async_get_layout(paired_panel)
    assert document is not None
    assert [screen["id"] for screen in document["screens"]] == [
        "home",
        "old_alarm",
    ]
    assert assembly_has_no_library_keys(document)
    layout.validate_document(
        document,
        load_registry(),
        paired_panel.data[const.CONF_DEVICE_ID],
    )


async def test_promoted_archived_screen_becomes_reusable_global(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local(
                    "old_alarm",
                    "kitchen",
                    archived=True,
                    archived_from="Kitchen",
                ),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home"],
                    panel_entry_id=paired_panel.entry_id,
                ),
                "bedroom": _display("bedroom", ["home"], name="Bedroom"),
            },
        )
    )

    promoted = await manager.async_promote_screen("old_alarm")
    screen = next(
        screen
        for screen in promoted["library"]["screens"]
        if screen["id"] == "old_alarm"
    )
    assert screen["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert "owner_display_id" not in screen
    assert "archived" not in screen
    assert "archived_from" not in screen

    composed = copy.deepcopy(promoted["library"])
    composed["displays"]["bedroom"]["order"] = ["home", "old_alarm"]
    await manager.async_save_library(composed)

    assembled = library.assemble_document(
        composed,
        "bedroom",
        "device-two",
        1,
    )
    assert [screen["id"] for screen in assembled["screens"]] == [
        "home",
        "old_alarm",
    ]
    _validate(composed)


async def test_delete_last_carousel_screen_removes_display_and_resets_panel(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    """Deleting the only carousel screen removes the display and resets it."""
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local("living_room_media", "living_room"),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["living_room_media"],
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_DELETE_SCREEN,
            "screen_id": "living_room_media",
        }
    )
    result = (await client.receive_json())["result"]

    assert "living_room" not in result["library"]["displays"]
    assert [screen["id"] for screen in result["library"]["screens"]] == ["home"]
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    _validate(result["library"])


def test_duplicate_archived_screen_clears_archive_and_regenerates_cards() -> None:
    document = _library(
        screens=[
            _global("home"),
            _local(
                "old_alarm",
                "kitchen",
                [_navigate("home", "card_old")],
                archived=True,
                archived_from="Kitchen",
            ),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    updated, new_id = library.duplicate_screen(document, "old_alarm")

    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert clone["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert "owner_display_id" not in clone
    assert "archived" not in clone
    assert "archived_from" not in clone
    assert clone["instances"][0]["id"] != "card_old"
    _validate(updated)


# ---------------------------------------------------------------------------
# Panel replacement and config-entry deletion.
# ---------------------------------------------------------------------------


async def test_removing_an_entry_unassigns_but_keeps_display_and_locals(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local("living_room_media", "living_room"),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home", "living_room_media"],
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )

    await hass.config_entries.async_remove(paired_panel.entry_id)
    await hass.async_block_till_done()

    stored = await manager.library_store.async_load()
    assert stored is not None
    display = stored["displays"]["living_room"]
    assert display["panel_entry_id"] is None
    assert display["order"] == ["home", "living_room_media"]
    assert any(
        screen["id"] == "living_room_media"
        and screen["scope"] == const.SCREEN_SCOPE_LOCAL
        for screen in stored["screens"]
    )


async def test_reassigning_a_panel_resets_old_and_keeps_composition(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())
    document = _library(
        screens=[
            _global("home"),
            _local("living_room_media", "living_room"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "living_room_media"],
                panel_entry_id=paired_panel.entry_id,
            )
        },
    )
    await manager.async_save_library(document)
    assert await manager.async_get_layout(paired_panel) is not None

    replacement = copy.deepcopy(document)
    replacement["displays"]["living_room"]["panel_entry_id"] = second.entry_id
    result = await manager.async_save_library(replacement)

    # The old panel is explicitly unassigned -> reset, not left stale.
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    assert await manager.async_get_layout(paired_panel) is None

    # The replacement receives the same composition and local screen.
    new_document = await manager.async_get_layout(second)
    assert new_document is not None
    assert [screen["id"] for screen in new_document["screens"]] == [
        "home",
        "living_room_media",
    ]
    assert new_document["display"]["order"] == ["home", "living_room_media"]


# ---------------------------------------------------------------------------
# Built-in relay resolution.
# ---------------------------------------------------------------------------


async def test_relay_resolves_to_each_assigned_panels_own_switch(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())
    document = _library(
        screens=[_global("home", [_relay_card(2)])],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id=paired_panel.entry_id,
            ),
            "bedroom": _display(
                "bedroom",
                ["home"],
                name="Bedroom",
                panel_entry_id=second.entry_id,
            ),
        },
    )

    await manager.async_save_library(document)

    first_document = await manager.async_get_layout(paired_panel)
    second_document = await manager.async_get_layout(second)
    assert first_document is not None and second_document is not None
    first_instance = first_document["screens"][0]["instances"][0]
    second_instance = second_document["screens"][0]["instances"][0]

    assert first_instance["entity"] == _relay_entity_id(hass, paired_panel, 2)
    assert second_instance["entity"] == _relay_entity_id(hass, second, 2)
    assert first_instance["entity"] != second_instance["entity"]
    for instance in (first_instance, second_instance):
        assert "relay" not in instance

    # The shared library remains panel-independent.
    stored = await manager.library_store.async_load()
    assert stored is not None
    stored_instance = stored["screens"][0]["instances"][0]
    assert stored_instance["relay"] == 2
    assert "entity" not in stored_instance

    rows = {
        row["entry_id"]: row for row in (await manager.async_get_library())["panels"]
    }
    assert {relay["entity_id"] for relay in rows[paired_panel.entry_id]["relays"]} == {
        _relay_entity_id(hass, paired_panel, 1),
        _relay_entity_id(hass, paired_panel, 2),
    }


def test_assembly_never_emits_a_relay_key() -> None:
    """A relay index is library-only, even when its value is null.

    Regression: validation used to accept ``relay: null`` (because null was
    treated as absent) and assembly copied the key into the panel document.
    Both boundaries are asserted: validation rejects the null index, and a
    direct assembly strips any ``relay`` key regardless of value.
    """
    document = _library(
        screens=[
            _global(
                "home",
                [
                    {
                        "component": "main_light_card",
                        "id": "card_null_relay",
                        "relay": None,
                        "x": 24,
                        "y": 196,
                        "w": 320,
                        "h": 148,
                    }
                ],
            )
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(layout.LayoutError, match="relay"):
        _validate(document)

    assembled = library.assemble_document(
        document,
        "living_room",
        "device-one",
        1,
    )
    instance = assembled["screens"][0]["instances"][0]
    assert "relay" not in instance
    assert "entity" not in instance


async def test_relay_on_an_unassigned_display_blocks_the_save(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
) -> None:
    manager = _manager(hass)
    document = _library(
        screens=[_global("home", [_relay_card(1)])],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(
        layout.LayoutError,
        match='Display "Living Room" uses a built-in relay but has no panel',
    ):
        await manager.async_save_library(document)

    assert await manager.library_store.async_load() is None


# ---------------------------------------------------------------------------
# Publish semantics.
# ---------------------------------------------------------------------------


async def test_publish_leaves_never_assigned_panels_untouched_on_unassign(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    never = await add_paired_panel(await panel_identity_factory())

    first = await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            }
        )
    )
    assert first["results"][paired_panel.entry_id] == {
        "pushed": False,
        "revision": 1,
    }
    assert never.entry_id not in first["results"]
    assert await manager.layout_store.async_is_reset(never.entry_id) is False
    assert await manager.async_get_layout(never) is None

    # Dropping the display is an explicit unassignment of the first panel.
    second = await manager.async_save_library(_library(displays={}))

    assert set(second["results"]) == {paired_panel.entry_id}
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    assert await manager.async_get_layout(paired_panel) is None
    assert await manager.layout_store.async_is_reset(never.entry_id) is False
    assert await manager.async_get_layout(never) is None


# ---------------------------------------------------------------------------
# Panel rows and WebSocket surface.
# ---------------------------------------------------------------------------


async def test_library_get_panel_row_reports_online_display_and_relays(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    hass_ws_client,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                    header={"enabled": True, "title": "Kitchen"},
                )
            }
        )
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": const.WS_TYPE_LIBRARY_GET})
    result = (await client.receive_json())["result"]
    row = next(
        row for row in result["panels"] if row["entry_id"] == paired_panel.entry_id
    )

    assert row["online"] is True
    assert row["connected"] is True
    assert row["assigned_display_id"] == "living_room"
    assert row["display"] == result["library"]["displays"]["living_room"]
    assert row["display"]["id"] == "living_room"
    assert row["relays"] == [
        {"index": 1, "entity_id": _relay_entity_id(hass, paired_panel, 1)},
        {"index": 2, "entity_id": _relay_entity_id(hass, paired_panel, 2)},
    ]
    await conn.close()


async def test_ws_screen_commands_validate_their_inputs(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            displays={"living_room": _display("living_room", ["home"])},
        )
    )
    client = await hass_ws_client(hass)

    # A local duplicate needs a display.
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_DUPLICATE,
            "screen_id": "home",
            "scope": const.SCREEN_SCOPE_LOCAL,
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert "needs a known display" in response["error"]["message"]

    # A local duplicate of a global screen succeeds and keeps the owner.
    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_LIBRARY_DUPLICATE,
            "screen_id": "home",
            "scope": const.SCREEN_SCOPE_LOCAL,
            "display_id": "living_room",
        }
    )
    duplicate = (await client.receive_json())["result"]
    duplicate_id = duplicate["screen_id"]
    local = next(
        screen
        for screen in duplicate["library"]["screens"]
        if screen["id"] == duplicate_id
    )
    assert local["scope"] == const.SCREEN_SCOPE_LOCAL
    assert local["owner_display_id"] == "living_room"

    # Tailor only accepts global screens.
    await client.send_json(
        {
            "id": 3,
            "type": const.WS_TYPE_LIBRARY_TAILOR,
            "display_id": "living_room",
            "screen_id": duplicate_id,
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert "only a global screen" in response["error"]["message"]

    # Restore only accepts archived screens.
    await client.send_json(
        {
            "id": 4,
            "type": const.WS_TYPE_LIBRARY_RESTORE,
            "screen_id": "home",
            "display_id": "living_room",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert "only an archived screen" in response["error"]["message"]

    # Deleting an unknown screen is a clear validation error.
    await client.send_json(
        {
            "id": 5,
            "type": const.WS_TYPE_LIBRARY_DELETE_SCREEN,
            "screen_id": "missing",
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert "unknown screen" in response["error"]["message"]


async def test_ws_tailor_pushes_copy_to_owner_and_global_to_other_display(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    add_paired_panel,
    panel_identity_factory,
    connect_panel,
    hass_ws_client,
) -> None:
    manager = _manager(hass)
    second_identity = await panel_identity_factory()
    second = await add_paired_panel(second_identity)

    first_conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await first_conn.send(const.TYPE_HELLO, device=panel_identity.device_id)
    second_conn = await connect_panel(hass.http.app, second_identity.access_token)
    await second_conn.send(const.TYPE_HELLO, device=second_identity.device_id)

    initial = _library(
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id=paired_panel.entry_id,
            ),
            "bedroom": _display(
                "bedroom",
                ["home"],
                name="Bedroom",
                panel_entry_id=second.entry_id,
            ),
        },
    )
    await manager.async_save_library(initial)
    first_initial = await first_conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    second_initial = await second_conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert first_initial is not None and second_initial is not None
    assert [s["id"] for s in first_initial["layout"]["screens"]] == ["home"]
    assert [s["id"] for s in second_initial["layout"]["screens"]] == ["home"]

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_TAILOR,
            "display_id": "living_room",
            "screen_id": "home",
        }
    )
    tailored = (await client.receive_json())["result"]
    assert tailored["screen_id"] == "living_room_home"

    first_message = await first_conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    second_message = await second_conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert first_message is not None and second_message is not None

    assert [s["id"] for s in first_message["layout"]["screens"]] == ["living_room_home"]
    assert first_message["layout"]["display"]["order"] == ["living_room_home"]
    # The other display keeps the global screen it was composed with.
    assert [s["id"] for s in second_message["layout"]["screens"]] == ["home"]
    assert second_message["layout"]["display"]["order"] == ["home"]

    await first_conn.close()
    await second_conn.close()
