"""The shared screen library: validation, assembly, migration, and storage."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.habi_panel import const, layout, library
from custom_components.habi_panel.registry import load_registry
from custom_components.habi_panel.session import SessionManager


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
        "schema_version": 3,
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


def _navigate_card(target: str, card_id: str = "card_navigate") -> dict[str, Any]:
    return {
        "component": "main_light_card",
        "id": card_id,
        "action": "navigate",
        "action_target": target,
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
    }


def _relay_card(relay: int = 1, card_id: str = "card_lights") -> dict[str, Any]:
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


def _panel_document(
    device_id: str,
    screens: list[str],
    *,
    chrome: dict[str, Any] | None = None,
    display: dict[str, Any] | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": 1,
        "revision": 1,
        "device": device_id,
        "screens": [{"id": screen_id, "instances": []} for screen_id in screens],
    }
    if chrome is not None:
        document["chrome"] = chrome
    if display is not None:
        document["display"] = display
    return document


def test_validate_library_accepts_screens_and_displays() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _global("rooms"),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={
            "kitchen": _display(
                "kitchen",
                ["home", "kitchen_alarm"],
                name="Kitchen",
                panel_entry_id="entry-one",
                header={"enabled": True, "title": "Kitchen"},
            ),
            "living_room": _display(
                "living_room",
                ["home", "rooms"],
                name="Living Room",
                panel_entry_id="entry-two",
            ),
        },
    )
    library.validate_library(
        library_document,
        load_registry(),
        {"entry-one", "entry-two"},
    )


def test_validate_library_accepts_an_empty_library() -> None:
    library.validate_library(_library(screens=[]), load_registry())


@pytest.mark.parametrize(
    ("library_document", "message"),
    [
        ({"schema_version": 1, "screens": [], "displays": {}}, "expected 3"),
        (
            {
                "schema_version": 3,
                "screens": [],
                "displays": {},
                "extra": True,
            },
            "unknown keys",
        ),
        (
            {"schema_version": 3, "screens": [], "displays": {}, "revision": -1},
            "at least 0",
        ),
        (
            {"schema_version": 3, "screens": {}, "displays": {}},
            "expected a list",
        ),
        (
            {
                "schema_version": 3,
                "screens": [_global("home"), _global("home")],
                "displays": {},
            },
            "duplicate screen id",
        ),
        (
            {
                "schema_version": 3,
                "screens": [{"id": "home", "instances": []}],
                "displays": {},
            },
            "scope",
        ),
        (
            {
                "schema_version": 3,
                "screens": [
                    {
                        "id": "home",
                        "scope": [],
                        "instances": [],
                    }
                ],
                "displays": {},
            },
            "scope",
        ),
        (
            {
                "schema_version": 3,
                "screens": [
                    {
                        "id": "home",
                        "scope": const.SCREEN_SCOPE_GLOBAL,
                        "owner_display_id": "living_room",
                        "instances": [],
                    }
                ],
                "displays": {},
            },
            "forbidden on a global screen",
        ),
        (
            {
                "schema_version": 3,
                "screens": [
                    {
                        "id": "home",
                        "scope": const.SCREEN_SCOPE_LOCAL,
                        "instances": [],
                    }
                ],
                "displays": {},
            },
            "owner_display_id",
        ),
        (
            {
                "schema_version": 3,
                "screens": [_global("home", archived=True)],
                "displays": {},
            },
            "only valid on a local screen",
        ),
        (
            {
                "schema_version": 3,
                "screens": [
                    {
                        "id": "home",
                        "scope": "global",
                        "instances": [{"component": "missing_card"}],
                    }
                ],
                "displays": {},
            },
            "unknown component",
        ),
        (
            {
                "schema_version": 3,
                "screens": [
                    _global(f"screen{index}")
                    for index in range(const.MAX_LIBRARY_SCREENS + 1)
                ],
                "displays": {},
            },
            "more than 64 screens",
        ),
        (
            {
                "schema_version": 3,
                "screens": [],
                "displays": "none",
            },
            "expected an object",
        ),
    ],
)
def test_validate_library_rejects_bad_library(
    library_document: Any, message: str
) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        library.validate_library(library_document, load_registry())


@pytest.mark.parametrize(
    ("display", "message"),
    [
        (
            {
                "id": "living_room",
                "name": "Living Room",
                "order": ["home"],
                "home": "home",
            },
            "missing keys",
        ),
        (
            {
                "id": "living_room",
                "name": "Living Room",
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "extra": True,
            },
            "unknown keys",
        ),
        (
            _display("living_room", ["missing"], home="missing"),
            "unknown screen",
        ),
        (
            _display("living_room", ["home", "home"], home="home"),
            "duplicate screen",
        ),
        (
            _display("living_room", ["home"], home="rooms"),
            "must be one of",
        ),
        (
            _display("living_room", ["home"], return_after=9999),
            "outside",
        ),
        (
            _display("living_room", ["home"], header={"enabled": "yes"}),
            "expected a boolean",
        ),
        (
            _display(
                "living_room",
                ["home"],
                header={"widgets": {"sidebar": True}},
            ),
            "unknown keys",
        ),
        (
            {**_display("living_room", ["home"]), "id": "bedroom"},
            "must match the display key",
        ),
        (
            _display("living_room", ["home"], name=""),
            "non-empty string",
        ),
        (
            _display("living_room", ["home"], name="x" * 49),
            "longer than 48",
        ),
        (
            {**_display("living_room", ["home"]), "order": None},
            "order",
        ),
        (
            {**_display("living_room", ["home"]), "home": None},
            "home",
        ),
        (
            {**_display("living_room", ["home"]), "return_after": None},
            "return_after",
        ),
    ],
)
def test_validate_library_rejects_bad_displays(
    display: dict[str, Any], message: str
) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        library.validate_library(
            _library(displays={"living_room": display}), load_registry()
        )


def test_validate_library_rejects_non_slug_display_ids() -> None:
    library_document = _library(
        displays={
            "Living Room": _display(
                "Living Room",
                name="Living Room",
            )
        }
    )

    with pytest.raises(layout.LayoutError, match="lowercase letters"):
        library.validate_library(library_document, load_registry())


def test_validate_library_rejects_unknown_and_duplicate_panel_entries() -> None:
    unknown = _library(
        displays={
            "living_room": _display(
                "living_room",
                panel_entry_id="missing-entry",
            )
        }
    )
    with pytest.raises(layout.LayoutError, match="unknown config entry"):
        library.validate_library(unknown, load_registry(), {"entry-one"})

    duplicate = _library(
        displays={
            "living_room": _display(
                "living_room",
                panel_entry_id="entry-one",
            ),
            "bedroom": _display(
                "bedroom",
                ["home"],
                name="Bedroom",
                panel_entry_id="entry-one",
            ),
        }
    )
    with pytest.raises(layout.LayoutError, match="already assigned"):
        library.validate_library(duplicate, load_registry(), {"entry-one"})


def test_validate_library_rejects_archived_and_foreign_local_in_order() -> None:
    archived = _library(
        screens=[
            _global("home"),
            _local(
                "home_local",
                "living_room",
                archived=True,
                archived_from="Living Room",
            ),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "home_local"],
            )
        },
    )
    with pytest.raises(layout.LayoutError, match="archived screen"):
        library.validate_library(archived, load_registry())

    foreign = _library(
        screens=[_global("home"), _local("kitchen_alarm", "kitchen")],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "kitchen_alarm"],
            )
        },
    )
    with pytest.raises(layout.LayoutError, match="owned by another display"):
        library.validate_library(foreign, load_registry())


def test_validate_library_allows_more_screens_than_one_panel_document() -> None:
    screens = [_global(f"screen{index}") for index in range(12)]
    library_document = _library(
        screens=screens,
        displays={
            "living_room": _display(
                "living_room",
                [f"screen{index}" for index in range(8)],
            )
        },
    )

    library.validate_library(library_document, load_registry())


def test_validate_library_enforces_the_reachable_screen_cap() -> None:
    screens = [_global(f"screen{index}") for index in range(9)]
    screens[0]["instances"] = [_navigate_card("screen8")]
    library_document = _library(
        screens=screens,
        displays={
            "living_room": _display(
                "living_room",
                [f"screen{index}" for index in range(8)],
            )
        },
    )

    with pytest.raises(
        layout.LayoutError,
        match="uses 9 screens including linked screens",
    ):
        library.validate_library(library_document, load_registry())


def test_validate_library_rejects_a_relay_without_an_assigned_panel() -> None:
    library_document = _library(
        screens=[_global("home", [_relay_card()])],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(
        layout.LayoutError,
        match="uses a built-in relay but has no panel assigned",
    ):
        library.validate_library(library_document, load_registry())


def test_validate_library_rejects_an_orphan_live_local_screen() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(layout.LayoutError, match="unknown display"):
        library.validate_library(library_document, load_registry())


def test_validate_library_allows_an_archived_orphan_local_screen() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _local(
                "old_alarm",
                "kitchen",
                archived=True,
                archived_from="Kitchen",
            ),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    library.validate_library(library_document, load_registry())


def test_validate_library_rejects_bad_navigation_scopes() -> None:
    global_to_local = _library(
        screens=[
            _global("home", [_navigate_card("bedroom_alarm")]),
            _local("bedroom_alarm", "bedroom"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    with pytest.raises(layout.LayoutError, match="global screens"):
        library.validate_library(global_to_local, load_registry())

    local_to_other = _library(
        screens=[
            _local("bedroom_home", "bedroom", [_navigate_card("kitchen_alarm")]),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={"bedroom": _display("bedroom", ["bedroom_home"], name="Bedroom")},
    )
    with pytest.raises(layout.LayoutError, match="owned by another display"):
        library.validate_library(local_to_other, load_registry())

    local_to_archived = _library(
        screens=[
            _local(
                "bedroom_home",
                "bedroom",
                [_navigate_card("bedroom_old")],
            ),
            _local(
                "bedroom_old",
                "bedroom",
                archived=True,
                archived_from="Bedroom",
            ),
        ],
        displays={"bedroom": _display("bedroom", ["bedroom_home"], name="Bedroom")},
    )
    with pytest.raises(layout.LayoutError, match="archived screen"):
        library.validate_library(local_to_archived, load_registry())


def test_validate_library_allows_local_and_global_navigation_targets() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _global("rooms"),
            _local(
                "kitchen_home",
                "kitchen",
                [_navigate_card("kitchen_alarm"), _navigate_card("rooms", "card_2")],
            ),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={
            "kitchen": _display(
                "kitchen",
                ["kitchen_home"],
                name="Kitchen",
                panel_entry_id="entry-one",
            )
        },
    )
    library.validate_library(library_document, load_registry(), {"entry-one"})


def test_validate_library_allows_navigate_to_a_screen_outside_the_order() -> None:
    library_document = _library(
        screens=[
            _global("home", [_navigate_card("rooms")]),
            _global("rooms"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )
    library.validate_library(library_document, load_registry())


def test_assemble_document_emits_the_reachable_set_only() -> None:
    library_document = _library(
        screens=[
            _global("home", [_navigate_card("media", "card_home")]),
            _global("cameras"),
            _global("media", [_navigate_card("lights", "card_media")]),
            _global("lights"),
            _global("unused"),
            _local("bedroom_alarm", "bedroom"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "cameras"],
                name="Living Room",
                panel_entry_id="entry-one",
                return_after=0,
                header={"enabled": True, "title": "Living Room"},
            )
        },
    )

    document = library.assemble_document(
        library_document,
        "living_room",
        "device-one",
        7,
    )

    assert document["schema_version"] == const.LAYOUT_SCHEMA_VERSION
    assert document["revision"] == 7
    assert document["device"] == "device-one"
    assert [screen["id"] for screen in document["screens"]] == [
        "home",
        "cameras",
        "media",
        "lights",
    ]
    assert all("scope" not in screen for screen in document["screens"])
    assert document["display"] == {
        "order": ["home", "cameras"],
        "home": "home",
        "return_after": 0,
    }
    assert document["chrome"] == {"header": {"enabled": True, "title": "Living Room"}}
    layout.validate_document(document, load_registry(), "device-one")


def test_assemble_document_skips_a_foreign_local_in_the_order() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home", "kitchen_alarm"],
            )
        },
    )

    document = library.assemble_document(
        library_document,
        "living_room",
        "device-one",
        1,
    )

    assert [screen["id"] for screen in document["screens"]] == ["home"]
    assert document["display"]["order"] == ["home"]
    layout.validate_document(document, load_registry(), "device-one")


def test_assemble_document_strips_footer_and_pinned_chrome() -> None:
    library_document = _library(
        screens=[
            _global(
                "home",
                [
                    {"component": "context_header", "pinned": True},
                    {"component": "navigation_dock", "pinned": True},
                ],
                chrome={"header": False, "footer": False},
            ),
            _global("rooms"),
        ],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                header={"enabled": True, "title": "Kitchen"},
            )
        },
    )

    document = library.assemble_document(
        library_document,
        "living_room",
        "device-one",
        1,
    )

    assert [screen["id"] for screen in document["screens"]] == ["home"]
    assert document["screens"][0]["instances"] == []
    assert document["screens"][0]["chrome"] == {"header": False}
    assert document["chrome"] == {"header": {"enabled": True, "title": "Kitchen"}}
    assert document["screens"][0] is not library_document["screens"][0]


def test_assemble_document_resolves_a_builtin_relay() -> None:
    library_document = _library(
        screens=[_global("home", [_relay_card(2)])],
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
        1,
        ["switch.panel_relay_1", "switch.panel_relay_2"],
    )

    instance = document["screens"][0]["instances"][0]
    assert instance["entity"] == "switch.panel_relay_2"
    assert "relay" not in instance
    layout.validate_document(document, load_registry(), "device-one")


def test_assemble_document_strips_a_null_relay_key() -> None:
    library_document = _library(
        screens=[
            _global(
                "home",
                [
                    {
                        "component": "main_light_card",
                        "id": "card_lights",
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

    document = library.assemble_document(
        library_document,
        "living_room",
        "device-one",
        1,
    )

    assert "relay" not in document["screens"][0]["instances"][0]


def test_assemble_document_rejects_an_unresolved_relay() -> None:
    library_document = _library(
        screens=[_global("home", [_relay_card(1)])],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                name="Living Room",
                panel_entry_id="entry-one",
            )
        },
    )

    with pytest.raises(layout.LayoutError, match='Display "Living Room"'):
        library.assemble_document(
            library_document,
            "living_room",
            "device-one",
            1,
            [None, None],
        )


def test_assemble_document_requires_a_display() -> None:
    with pytest.raises(layout.LayoutError, match="no display"):
        library.assemble_document(_library(), "living_room", "device-one", 1)


async def test_library_store_roundtrip(hass: HomeAssistant) -> None:
    store = library.LibraryStore(hass)
    assert await store.async_load() is None

    library_document = _library(
        displays={"living_room": _display(panel_entry_id="entry-one")}
    )
    await store.async_save(library_document)
    assert await store.async_load() == library_document

    await store.async_remove()
    assert await store.async_load() is None


def test_migrate_merges_screens_and_builds_v2_displays() -> None:
    first_header = {"enabled": True, "title": "Kitchen"}
    documents = {
        "entry-one": _panel_document(
            "device-one",
            ["home", "rooms"],
            chrome={"header": first_header, "footer": {"enabled": True}},
            display={
                "order": ["home", "rooms"],
                "home": "rooms",
                "return_after": 0,
            },
        ),
        "entry-two": _panel_document(
            "device-two",
            ["rooms", "lights"],
        ),
    }

    migrated = library.migrate_from_panel_documents(
        documents,
        entry_names={"entry-one": "Kitchen", "entry-two": "Bedroom"},
    )

    assert migrated["schema_version"] == 3
    assert [screen["id"] for screen in migrated["screens"]] == [
        "home",
        "rooms",
        "lights",
    ]
    assert all(
        screen["scope"] == const.SCREEN_SCOPE_GLOBAL for screen in migrated["screens"]
    )
    assert migrated["revision"] == 1

    first = migrated["displays"]["kitchen"]
    assert first == {
        "id": "kitchen",
        "name": "Kitchen",
        "panel_entry_id": "entry-one",
        "order": ["home", "rooms"],
        "home": "rooms",
        "return_after": 0,
        "header": first_header,
    }
    second = migrated["displays"]["bedroom"]
    assert second == {
        "id": "bedroom",
        "name": "Bedroom",
        "panel_entry_id": "entry-two",
        "order": ["rooms", "lights"],
        "home": "rooms",
        "return_after": const.DEFAULT_RETURN_AFTER,
        # No ``chrome`` and no pinned header: the old panel had no header.
        "header": {"enabled": False},
    }

    # The first document's screen wins the merge.
    assert migrated["screens"][1] == _global("rooms")


def test_migrate_caps_screens_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    screen_ids = [f"screen{index}" for index in range(const.MAX_LIBRARY_SCREENS + 2)]
    migrated = library.migrate_from_panel_documents(
        {"entry-one": _panel_document("device-one", screen_ids)}
    )

    assert [screen["id"] for screen in migrated["screens"]] == screen_ids[
        : const.MAX_LIBRARY_SCREENS
    ]
    assert (
        migrated["displays"]["entry_one"]["order"]
        == screen_ids[: const.MAX_LIBRARY_SCREENS]
    )
    assert "extra screens were dropped" in caplog.text


def test_migrate_ignores_missing_documents() -> None:
    migrated = library.migrate_from_panel_documents(
        {"entry-one": None, "entry-two": _panel_document("device-two", ["home"])}
    )
    assert list(migrated["displays"]) == ["entry_two"]


def test_migrate_v1_library_preserves_composition_and_marks_global() -> None:
    stored = {
        "schema_version": 1,
        "revision": 5,
        "screens": [
            {"id": "home", "instances": []},
            {"id": "rooms", "instances": []},
        ],
        "displays": {
            "entry-one": {
                "order": ["home", "missing"],
                "home": "missing",
                "return_after": 0,
                "header": {"enabled": True, "title": "Kitchen"},
            }
        },
    }

    migrated = library.migrate_v1_library(stored, {"entry-one": "Dev Panel"})

    assert migrated["schema_version"] == 3
    assert migrated["revision"] == 5
    assert [screen["scope"] for screen in migrated["screens"]] == [
        const.SCREEN_SCOPE_GLOBAL,
        const.SCREEN_SCOPE_GLOBAL,
    ]
    assert migrated["displays"] == {
        "dev_panel": {
            "id": "dev_panel",
            "name": "Dev Panel",
            "panel_entry_id": "entry-one",
            "order": ["home"],
            "home": "home",
            "return_after": 0,
            "header": {"enabled": True, "title": "Kitchen"},
        }
    }


def test_migrate_v1_library_slugifies_display_ids() -> None:
    stored = {
        "schema_version": 1,
        "revision": 0,
        "screens": [{"id": "home", "instances": []}],
        "displays": {
            "entry-one": {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            }
        },
    }

    migrated = library.migrate_v1_library(
        stored,
        {"entry-one": "Living Room / Main"},
    )

    assert list(migrated["displays"]) == ["living_room_main"]
    assert migrated["displays"]["living_room_main"]["name"] == "Living Room / Main"
    library.validate_library(migrated, load_registry(), {"entry-one"})


def test_migrate_truncates_long_entry_names() -> None:
    stored = {
        "schema_version": 1,
        "revision": 0,
        "screens": [{"id": "home", "instances": []}],
        "displays": {
            "entry-one": {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            }
        },
    }

    migrated = library.migrate_v1_library(
        stored,
        {"entry-one": "A" * (const.MAX_DISPLAY_NAME + 10)},
    )

    display = next(iter(migrated["displays"].values()))
    assert display["name"] == "A" * const.MAX_DISPLAY_NAME
    assert len(display["id"]) <= const.MAX_DISPLAY_ID
    library.validate_library(migrated, load_registry())


def test_migrate_v1_library_disambiguates_display_ids() -> None:
    stored = {
        "schema_version": 1,
        "revision": 0,
        "screens": [{"id": "home", "instances": []}],
        "displays": {
            "entry-one": {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            },
            "entry-two": {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            },
        },
    }

    migrated = library.migrate_v1_library(
        stored,
        {"entry-one": "Bedroom", "entry-two": "Bedroom"},
    )

    assert list(migrated["displays"]) == ["bedroom", "bedroom_2"]
    assert migrated["displays"]["bedroom_2"]["panel_entry_id"] == "entry-two"


def _manager(hass: HomeAssistant) -> SessionManager:
    return hass.data[const.DOMAIN]


async def test_get_library_migrates_legacy_documents(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second_identity = await panel_identity_factory()
    second = await add_paired_panel(second_identity)

    await manager.async_save_layout(
        paired_panel,
        _panel_document(
            paired_panel.data[const.CONF_DEVICE_ID],
            ["home", "rooms"],
            chrome={"header": {"enabled": True, "title": "Kitchen"}},
            display={
                "order": ["home", "rooms"],
                "home": "rooms",
                "return_after": 0,
            },
        ),
    )
    await manager.async_save_layout(
        second,
        _panel_document(second.data[const.CONF_DEVICE_ID], ["rooms", "lights"]),
    )

    result = await manager.async_get_library()
    library_document = result["library"]

    assert library_document["schema_version"] == 3
    assert [screen["id"] for screen in library_document["screens"]] == [
        "home",
        "rooms",
        "lights",
    ]
    displays = library_document["displays"]
    first_display = next(
        display
        for display in displays.values()
        if display["panel_entry_id"] == paired_panel.entry_id
    )
    second_display = next(
        display
        for display in displays.values()
        if display["panel_entry_id"] == second.entry_id
    )
    assert first_display["home"] == "rooms"
    assert second_display["order"] == ["rooms", "lights"]
    assert second_display["home"] == "rooms"

    rows = {row["entry_id"]: row for row in result["panels"]}
    assert rows[paired_panel.entry_id]["display"] == first_display
    assert rows[paired_panel.entry_id]["assigned_display_id"] == first_display["id"]
    assert rows[paired_panel.entry_id]["online"] is False
    assert len(rows[paired_panel.entry_id]["relays"]) == 2
    assert rows[paired_panel.entry_id]["has_layout"] is True

    # Migration is persisted and is not repeated on the next read.
    assert await library.LibraryStore(hass).async_load() == library_document
    assert (await manager.async_get_library())["library"] == library_document


async def test_get_library_migrates_a_stored_v1_library(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    stored = {
        "schema_version": 1,
        "revision": 4,
        "screens": [{"id": "home", "instances": []}],
        "displays": {
            paired_panel.entry_id: {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": True},
            }
        },
    }
    await manager.library_store.async_save(stored)

    result = await manager.async_get_library()

    assert result["library"]["schema_version"] == 3
    display = next(iter(result["library"]["displays"].values()))
    assert display["panel_entry_id"] == paired_panel.entry_id
    assert display["name"] == paired_panel.title
    assert (await manager.library_store.async_load())["schema_version"] == 3


async def test_v1_migration_nulls_stale_panel_assignments(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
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

    persisted = await manager.library_store.async_load()
    persisted_stale = next(
        display
        for display in persisted["displays"].values()
        if display["name"] == "gone-entry"
    )
    assert persisted_stale["panel_entry_id"] is None


async def test_save_library_pushes_assigned_and_resets_unassigned(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    add_paired_panel,
    panel_identity_factory,
    connect_panel,
) -> None:
    manager = _manager(hass)
    second_identity = await panel_identity_factory()
    second = await add_paired_panel(second_identity)

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)

    events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        const.EVENT_LIBRARY_UPDATED, lambda event: events.append(dict(event.data))
    )

    library_document = _library(
        screens=[_global("home"), _global("rooms")],
        displays={
            "living_room": _display(
                "living_room",
                ["home"],
                panel_entry_id=paired_panel.entry_id,
                header={"enabled": True, "title": "Kitchen"},
            ),
            "bedroom": _display(
                "bedroom",
                ["home", "rooms"],
                name="Bedroom",
                panel_entry_id=second.entry_id,
                return_after=0,
            ),
        },
    )
    result = await manager.async_save_library(library_document)

    assert result["library"]["revision"] == 1
    assert result["results"][paired_panel.entry_id] == {
        "pushed": True,
        "revision": 1,
    }
    assert result["results"][second.entry_id] == {
        "pushed": False,
        "revision": 1,
    }

    message = await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert message is not None
    document = message["layout"]
    assert document["device"] == paired_panel.data[const.CONF_DEVICE_ID]
    assert [screen["id"] for screen in document["screens"]] == ["home"]
    assert document["display"] == {
        "order": ["home"],
        "home": "home",
        "return_after": const.DEFAULT_RETURN_AFTER,
    }
    assert document["chrome"] == {"header": {"enabled": True, "title": "Kitchen"}}
    assert "footer" not in document["chrome"]

    assert await manager.async_get_layout(second) is not None

    # Publishing without a display for the second panel resets it.
    without_second = copy.deepcopy(library_document)
    del without_second["displays"]["bedroom"]
    second_result = await manager.async_save_library(without_second)

    assert second_result["library"]["revision"] == 2
    assert second_result["results"][second.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(second.entry_id) is True

    await hass.async_block_till_done()
    assert events == [{"revision": 1}, {"revision": 2}]
    await conn.close()


async def test_save_library_leaves_never_assigned_panels_untouched(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())

    result = await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            }
        )
    )

    assert second.entry_id not in result["results"]
    assert await manager.async_get_layout(second) is None
    assert await manager.layout_store.async_is_reset(second.entry_id) is False


async def test_save_library_rejects_invalid_library(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    with pytest.raises(layout.LayoutError, match="expected 3"):
        await manager.async_save_library({"schema_version": 1})

    assert await manager.library_store.async_load() is None


async def test_save_library_rejects_unknown_top_level_keys(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(displays={})
    library_document["extra"] = True

    with pytest.raises(layout.LayoutError, match="unknown keys"):
        await manager.async_save_library(library_document)

    assert await manager.library_store.async_load() is None


async def test_save_library_rejects_non_object_displays(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(displays={})
    library_document["displays"] = "none"

    with pytest.raises(layout.LayoutError, match="expected an object"):
        await manager.async_save_library(library_document)

    assert await manager.library_store.async_load() is None


async def test_save_library_rejects_losing_a_live_local_screen(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    """Omitting a display without archiving its locals is a validation error."""
    manager = _manager(hass)
    library_document = _library(
        screens=[
            _global("home"),
            _local("kitchen_alarm", "kitchen"),
        ],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(layout.LayoutError, match="unknown display"):
        await manager.async_save_library(library_document)

    assert await manager.library_store.async_load() is None


async def test_save_library_keeps_displays_for_unknown_entry_ids(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    result = await manager.async_save_library(
        _library(
            displays={
                "spare": _display(
                    "spare",
                    name="Spare",
                    panel_entry_id="removed-entry",
                ),
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                ),
            }
        )
    )

    assert set(result["library"]["displays"]) == {"spare", "living_room"}
    assert result["library"]["displays"]["spare"]["panel_entry_id"] is None
    assert "removed-entry" not in result["results"]


async def test_panel_replacement_keeps_local_screens_and_composition(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())
    library_document = _library(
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
    await manager.async_save_library(library_document)

    replacement = copy.deepcopy(library_document)
    replacement["displays"]["living_room"]["panel_entry_id"] = second.entry_id
    result = await manager.async_save_library(replacement)

    display = result["library"]["displays"]["living_room"]
    assert display["panel_entry_id"] == second.entry_id
    assert display["order"] == ["home", "living_room_media"]
    assert any(
        screen["id"] == "living_room_media"
        and screen.get("owner_display_id") == "living_room"
        for screen in result["library"]["screens"]
    )
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert result["results"][second.entry_id]["pushed"] is False


async def test_reset_library_archives_local_screens_and_resets_then_clears(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
    connect_panel,
    panel_identity,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(const.TYPE_HELLO, device=panel_identity.device_id)

    await manager.async_save_library(
        _library(
            screens=[
                _global("home"),
                _local("kitchen_alarm", "kitchen"),
            ],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home"],
                    panel_entry_id=paired_panel.entry_id,
                ),
                "kitchen": _display(
                    "kitchen",
                    ["home", "kitchen_alarm"],
                    name="Kitchen",
                ),
            },
        )
    )
    assert (await conn.next_message_of_type(const.TYPE_BOOTSTRAP)) is not None

    result = await manager.async_reset_library(display_id="kitchen")

    assert "kitchen" not in result["library"]["displays"]
    assert "living_room" in result["library"]["displays"]
    archived = next(
        screen
        for screen in result["library"]["screens"]
        if screen["id"] == "kitchen_alarm"
    )
    assert archived["archived"] is True
    assert archived["archived_from"] == "Kitchen"
    assert result["results"] == {}

    result = await manager.async_reset_library(display_id="living_room")
    assert result["library"]["displays"] == {}
    assert result["results"][paired_panel.entry_id]["pushed"] is True
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    assert second.entry_id not in result["results"]

    result = await manager.async_reset_library()
    assert result["library"] == library.empty_library()
    assert set(result["results"]) == {paired_panel.entry_id, second.entry_id}
    assert await manager.library_store.async_load() is None

    message = await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert message == {"type": const.TYPE_BOOTSTRAP, "layout": None}
    await conn.close()


async def test_reset_library_accepts_the_legacy_entry_id(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            }
        )
    )

    result = await manager.async_reset_library(entry_id=paired_panel.entry_id)

    assert result["library"]["displays"] == {}
    assert result["results"][paired_panel.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True


async def test_reset_library_prefers_display_id_over_entry_id(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())
    await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                ),
                "bedroom": _display(
                    "bedroom",
                    ["home"],
                    name="Bedroom",
                    panel_entry_id=second.entry_id,
                ),
            }
        )
    )
    assert await manager.async_get_layout(second) is not None

    result = await manager.async_reset_library(
        display_id="living_room",
        entry_id=second.entry_id,
    )

    assert "living_room" not in result["library"]["displays"]
    assert "bedroom" in result["library"]["displays"]
    assert set(result["results"]) == {paired_panel.entry_id}
    assert await manager.layout_store.async_is_reset(paired_panel.entry_id) is True
    assert await manager.layout_store.async_is_reset(second.entry_id) is False
    assert await manager.async_get_layout(second) is not None


async def test_reset_library_accepts_a_positional_entry_id(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            }
        )
    )

    result = await manager.async_reset_library(paired_panel.entry_id)

    assert result["library"]["displays"] == {}
    assert result["results"][paired_panel.entry_id]["pushed"] is False


async def test_ws_library_roundtrip(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    entry_id = paired_panel.entry_id

    await client.send_json({"id": 1, "type": const.WS_TYPE_LIBRARY_GET})
    first = (await client.receive_json())["result"]
    assert first["library"] == library.empty_library()
    assert first["panels"][0]["display"] is None
    assert first["panels"][0]["assigned_display_id"] is None

    display = _display("living_room", panel_entry_id=entry_id)
    library_document = _library(displays={"living_room": display})
    await client.send_json(
        {"id": 2, "type": const.WS_TYPE_LIBRARY_SAVE, "library": library_document}
    )
    saved = await client.receive_json()
    assert saved["success"] is True
    assert saved["result"]["library"]["revision"] == 1
    assert saved["result"]["results"][entry_id] == {
        "pushed": False,
        "revision": 1,
    }
    panel = saved["result"]["panels"][0]
    assert panel["display"] == display
    assert panel["assigned_display_id"] == "living_room"
    assert panel["online"] is False
    assert panel["relays"] == [
        {
            "index": index,
            "entity_id": er.async_get(hass).async_get_entity_id(
                "switch",
                const.DOMAIN,
                f"{paired_panel.data[const.CONF_DEVICE_ID]}_relay_{index}",
            ),
        }
        for index in (1, 2)
    ]

    await client.send_json(
        {"id": 3, "type": const.WS_TYPE_LIBRARY_RESET, "display_id": "living_room"}
    )
    reset = (await client.receive_json())["result"]
    assert reset["library"]["displays"] == {}
    assert reset["results"][entry_id]["pushed"] is False

    await client.send_json({"id": 4, "type": const.WS_TYPE_LIBRARY_RESET})
    cleared = (await client.receive_json())["result"]
    assert cleared["library"] == library.empty_library()
    assert cleared["panels"][0]["display"] is None


async def test_ws_library_save_rejects_invalid_library(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_SAVE,
            "library": {"schema_version": 1},
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"


async def test_ws_library_commands_require_admin(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    user = MockUser().add_to_hass(hass)
    refresh_token = await hass.auth.async_create_refresh_token(
        user, client_id="test-client", client_name="not-an-admin"
    )
    access_token = hass.auth.async_create_access_token(refresh_token)
    client = await hass_ws_client(hass, access_token=access_token)

    await client.send_json({"id": 1, "type": const.WS_TYPE_LIBRARY_GET})
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "unauthorized"


async def test_ws_tailor_promote_duplicate_and_delete(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[_global("home")],
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )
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
    new_id = tailored["screen_id"]
    assert new_id == "living_room_home"
    assert tailored["library"]["displays"]["living_room"]["order"] == [new_id]
    local = next(
        screen for screen in tailored["library"]["screens"] if screen["id"] == new_id
    )
    assert local["scope"] == const.SCREEN_SCOPE_LOCAL
    assert local["owner_display_id"] == "living_room"

    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_LIBRARY_DUPLICATE,
            "screen_id": new_id,
        }
    )
    duplicated = (await client.receive_json())["result"]
    duplicate_id = duplicated["screen_id"]
    assert duplicate_id != new_id
    assert any(
        screen["id"] == duplicate_id and screen["scope"] == const.SCREEN_SCOPE_GLOBAL
        for screen in duplicated["library"]["screens"]
    )

    await client.send_json(
        {
            "id": 3,
            "type": const.WS_TYPE_LIBRARY_PROMOTE,
            "screen_id": new_id,
        }
    )
    promoted = (await client.receive_json())["result"]
    promoted_screen = next(
        screen for screen in promoted["library"]["screens"] if screen["id"] == new_id
    )
    assert promoted_screen["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert "owner_display_id" not in promoted_screen

    await client.send_json(
        {
            "id": 4,
            "type": const.WS_TYPE_LIBRARY_DELETE_SCREEN,
            "screen_id": duplicate_id,
        }
    )
    deleted = (await client.receive_json())["result"]
    assert all(screen["id"] != duplicate_id for screen in deleted["library"]["screens"])


async def test_ws_restore_archived_screen(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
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
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )
    client = await hass_ws_client(hass)

    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LIBRARY_RESTORE,
            "screen_id": "old_alarm",
            "display_id": "living_room",
        }
    )
    result = (await client.receive_json())["result"]
    screen = next(
        screen for screen in result["library"]["screens"] if screen["id"] == "old_alarm"
    )
    assert screen["scope"] == const.SCREEN_SCOPE_LOCAL
    assert screen["owner_display_id"] == "living_room"
    assert "archived" not in screen


async def test_forget_layout_unassigns_the_display(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    """Deleting a pairing keeps the display and its local screens."""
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
    events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        const.EVENT_LIBRARY_UPDATED, lambda event: events.append(dict(event.data))
    )

    await manager.async_forget_layout(paired_panel)

    stored = await manager.library_store.async_load()
    assert stored is not None
    assert stored["displays"]["living_room"]["panel_entry_id"] is None
    assert any(screen["id"] == "living_room_media" for screen in stored["screens"])
    assert await manager.async_get_layout(paired_panel) is None
    await hass.async_block_till_done()
    assert events == [{"revision": stored["revision"]}]


async def test_save_library_uses_each_displays_header(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    """Every panel gets its own header and display, but only its screens."""
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())

    await manager.async_save_library(
        _library(
            screens=[_global("home"), _global("rooms"), _global("unused")],
            displays={
                "living_room": _display(
                    "living_room",
                    ["home"],
                    panel_entry_id=paired_panel.entry_id,
                    header={"enabled": True, "title": "Kitchen"},
                ),
                "bedroom": _display(
                    "bedroom",
                    ["home", "rooms"],
                    name="Bedroom",
                    panel_entry_id=second.entry_id,
                    return_after=0,
                    header={"enabled": False},
                ),
            },
        )
    )

    first = await manager.async_get_layout(paired_panel)
    assert first is not None
    assert first["chrome"] == {"header": {"enabled": True, "title": "Kitchen"}}
    assert first["display"] == {
        "order": ["home"],
        "home": "home",
        "return_after": const.DEFAULT_RETURN_AFTER,
    }
    assert [screen["id"] for screen in first["screens"]] == ["home"]

    other = await manager.async_get_layout(second)
    assert other is not None
    assert other["chrome"] == {"header": {"enabled": False}}
    assert other["display"]["return_after"] == 0
    assert [screen["id"] for screen in other["screens"]] == ["home", "rooms"]


async def test_save_library_advances_the_panel_revision(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(
        displays={
            "living_room": _display(
                "living_room",
                panel_entry_id=paired_panel.entry_id,
            )
        }
    )

    first = await manager.async_save_library(library_document)
    second = await manager.async_save_library(copy.deepcopy(library_document))

    assert first["library"]["revision"] == 1
    assert first["results"][paired_panel.entry_id]["revision"] == 1
    assert second["library"]["revision"] == 2
    assert second["results"][paired_panel.entry_id]["revision"] == 2
    assert (await manager.async_get_layout(paired_panel))["revision"] == 2


async def test_save_library_resolves_a_builtin_relay_for_the_panel(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    await manager.async_save_library(
        _library(
            screens=[_global("home", [_relay_card(1)])],
            displays={
                "living_room": _display(
                    "living_room",
                    panel_entry_id=paired_panel.entry_id,
                )
            },
        )
    )

    document = await manager.async_get_layout(paired_panel)
    assert document is not None
    instance = document["screens"][0]["instances"][0]
    assert instance["entity"] == er.async_get(hass).async_get_entity_id(
        "switch",
        const.DOMAIN,
        f"{paired_panel.data[const.CONF_DEVICE_ID]}_relay_1",
    )
    assert "relay" not in instance

    # The library itself stays panel-independent.
    stored = await manager.library_store.async_load()
    assert stored is not None
    stored_instance = stored["screens"][0]["instances"][0]
    assert stored_instance["relay"] == 1
    assert "entity" not in stored_instance


async def test_panel_rows_limit_relays_to_the_two_builtin_indices(
    hass: HomeAssistant,
    setup_habi: bool,
    panel_identity_factory,
) -> None:
    identity = await panel_identity_factory()
    name = f"Panel {identity.device_id[:8]}"
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        title=name,
        unique_id=identity.device_id,
        data={
            const.CONF_DEVICE_ID: identity.device_id,
            const.CONF_NAME: name,
            const.CONF_PANEL_URL: "http://192.168.1.42",
            const.CONF_HA_URL: "http://192.168.1.10:8123",
            const.CONF_USER_ID: identity.user_id,
            const.CONF_REFRESH_TOKEN_ID: identity.refresh_token_id,
            const.CONF_CAPABILITIES: {const.CAP_RELAYS: 4},
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    manager = _manager(hass)
    entities = manager._relay_entities(entry)
    assert len(entities) == const.MAX_BUILTIN_RELAYS
    assert [row["index"] for row in manager._relay_rows(entry)] == [1, 2]

    result = await manager.async_get_library()
    row = next(
        candidate
        for candidate in result["panels"]
        if candidate["entry_id"] == entry.entry_id
    )
    assert [relay["index"] for relay in row["relays"]] == [1, 2]


async def test_save_library_normalizes_a_missing_header(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(
        displays={
            "living_room": {
                "id": "living_room",
                "name": "Living Room",
                "panel_entry_id": paired_panel.entry_id,
                "order": ["home"],
                "home": "home",
                "return_after": 30,
            }
        }
    )

    result = await manager.async_save_library(library_document)

    display = result["library"]["displays"]["living_room"]
    assert display["header"] == library.default_header()
    document = await manager.async_get_layout(paired_panel)
    assert document is not None
    assert document["chrome"]["header"] == library.default_header()


def test_migrate_translates_legacy_pinned_header_removal() -> None:
    """Old documents removed the header by omitting the pinned instance."""
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-one",
        "screens": [
            {
                "id": "home",
                "instances": [{"component": "context_header", "pinned": True}],
            },
            {"id": "rooms", "instances": []},
        ],
    }

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    assert migrated["displays"]["entry_one"]["header"] == library.default_header()
    assert migrated["screens"][0].get("chrome") is None
    assert migrated["screens"][1]["chrome"] == {"header": False}


def test_migrate_preserves_a_display_order_subset() -> None:
    document = _panel_document(
        "device-one",
        ["home", "rooms", "lights"],
        display={
            "order": ["rooms", "home"],
            "home": "home",
            "return_after": 30,
        },
    )

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    assert migrated["displays"]["entry_one"]["order"] == ["rooms", "home"]
    assert migrated["displays"]["entry_one"]["home"] == "home"


def test_migrate_uses_legacy_footer_tabs_as_carousel_order() -> None:
    """The old dock tabs are the best available carousel order."""
    document = _panel_document(
        "device-one",
        ["home", "rooms", "lights"],
        chrome={
            "header": {"enabled": True},
            "footer": {
                "enabled": True,
                "tabs": [
                    {"label": "Rooms", "target": "rooms", "icon": "rooms"},
                    {"label": "Home", "target": "home", "icon": "home"},
                ],
            },
        },
    )

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    assert migrated["displays"]["entry_one"]["order"] == [
        "rooms",
        "home",
        "lights",
    ]
    assert migrated["displays"]["entry_one"]["home"] == "home"


def test_migrate_drops_legacy_footer_chrome() -> None:
    """The assembled document never carries the removed footer."""
    document = _panel_document(
        "device-one",
        ["home", "rooms"],
        chrome={
            "header": {"enabled": True, "title": "Kitchen"},
            "footer": {"enabled": True, "tabs": []},
        },
    )
    document["screens"][0]["chrome"] = {"header": False, "footer": False}
    document["screens"][1]["chrome"] = {"footer": False}

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    assert migrated["screens"][0]["chrome"] == {"header": False}
    assert "chrome" not in migrated["screens"][1]

    assembled = library.assemble_document(
        migrated,
        "entry_one",
        "device-one",
        1,
    )
    assert "footer" not in assembled["chrome"]
    for screen in assembled["screens"]:
        assert "footer" not in (screen.get("chrome") or {})
    layout.validate_document(assembled, load_registry(), "device-one")


def test_migrate_falls_back_for_invalid_home_and_timeout() -> None:
    document = _panel_document(
        "device-one",
        ["home", "rooms"],
        display={
            "order": ["home", "rooms"],
            "home": "missing",
            "return_after": const.MAX_RETURN_AFTER + 1,
        },
    )

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    display = migrated["displays"]["entry_one"]
    assert display["home"] == "home"
    assert display["return_after"] == const.DEFAULT_RETURN_AFTER


def test_migrate_strips_pinned_chrome_instances() -> None:
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-one",
        "screens": [
            {
                "id": "home",
                "instances": [
                    {"component": "context_header", "pinned": True},
                    {"component": "navigation_dock", "pinned": True},
                ],
            },
            {
                "id": "rooms",
                "instances": [{"component": "main_light_card"}],
            },
        ],
    }

    migrated = library.migrate_from_panel_documents({"entry-one": document})

    assert migrated["screens"][0]["instances"] == []
    assert migrated["screens"][1]["instances"] == [{"component": "main_light_card"}]


def test_migrate_repairs_duplicate_card_ids_across_documents() -> None:
    """Merging must not produce a library its own validator rejects."""
    card = {
        "component": "main_light_card",
        "id": "card_dup",
        "action": "navigate",
        "action_target": "s8",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
    }
    first = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-one",
        "screens": [{"id": f"s{index}", "instances": []} for index in range(7)],
    }
    first["screens"][0]["instances"] = [{**card, "action_target": "s0"}]
    second = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-two",
        "screens": [
            {"id": "s7", "instances": [card]},
            {"id": "s8", "instances": []},
        ],
    }

    migrated = library.migrate_from_panel_documents(
        {"entry-one": first, "entry-two": second},
        load_registry(),
    )

    assert [screen["id"] for screen in migrated["screens"]] == [
        f"s{index}" for index in range(9)
    ]
    repaired = migrated["screens"][0]["instances"][0]
    # The first document's card keeps its id; the second's duplicate is renamed.
    assert repaired["id"] == "card_dup"
    second_card = migrated["screens"][7]["instances"][0]
    assert second_card["id"] != "card_dup"
    assert second_card["action_target"] == "s8"
    library.validate_library(migrated, load_registry())


def test_migrate_repairs_targets_dropped_by_the_library_cap() -> None:
    screens = [{"id": f"s{index}", "instances": []} for index in range(64)]
    screens[0]["instances"] = [_navigate_card("s64")]
    first = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-one",
        "screens": screens,
    }
    second = {
        "schema_version": 1,
        "revision": 1,
        "device": "device-two",
        "screens": [{"id": "s64", "instances": []}],
    }

    migrated = library.migrate_from_panel_documents(
        {"entry-one": first, "entry-two": second}
    )

    assert "s64" not in [screen["id"] for screen in migrated["screens"]]
    repaired = migrated["screens"][0]["instances"][0]
    assert "action" not in repaired
    assert "action_target" not in repaired


def test_tailor_clones_and_remaps_one_display() -> None:
    library_document = _library(
        screens=[
            _global(
                "home",
                [
                    {
                        **_navigate_card("home", "card_home_nav"),
                        "action_target": "home",
                    }
                ],
            ),
            _local(
                "living_room_media",
                "living_room",
                [_navigate_card("home", "card_media_nav")],
            ),
            _local(
                "bedroom_media",
                "bedroom",
                [_navigate_card("home", "card_bedroom_nav")],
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

    updated, new_id = library.tailor_screen(
        library_document,
        "living_room",
        "home",
    )

    assert new_id == "living_room_home"
    clone = next(screen for screen in updated["screens"] if screen["id"] == new_id)
    assert clone["scope"] == const.SCREEN_SCOPE_LOCAL
    assert clone["owner_display_id"] == "living_room"
    assert clone["instances"][0]["action_target"] == new_id
    assert clone["instances"][0]["id"] != "card_home_nav"

    living = updated["displays"]["living_room"]
    assert living["order"] == [new_id, "living_room_media"]
    assert living["home"] == new_id
    local = next(
        screen for screen in updated["screens"] if screen["id"] == "living_room_media"
    )
    assert local["instances"][0]["action_target"] == new_id

    # The original global screen and the other display are untouched.
    global_home = next(
        screen for screen in updated["screens"] if screen["id"] == "home"
    )
    assert global_home["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert updated["displays"]["bedroom"]["order"] == ["home", "bedroom_media"]
    bedroom = next(
        screen for screen in updated["screens"] if screen["id"] == "bedroom_media"
    )
    assert bedroom["instances"][0]["action_target"] == "home"


def test_tailor_requires_a_global_screen() -> None:
    library_document = _library(
        screens=[_local("home_local", "living_room")],
        displays={
            "living_room": _display(
                "living_room",
                ["home_local"],
            )
        },
    )
    with pytest.raises(layout.LayoutError, match="only a global screen"):
        library.tailor_screen(library_document, "living_room", "home_local")


def test_tailor_requires_the_screen_in_the_display_carousel() -> None:
    library_document = _library(
        screens=[_global("home"), _global("design_only")],
        displays={"living_room": _display("living_room", ["home"])},
    )

    with pytest.raises(layout.LayoutError, match="not in the display carousel"):
        library.tailor_screen(library_document, "living_room", "design_only")


def test_archive_display_screens_archives_and_removes_display() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _local("kitchen_alarm", "kitchen"),
            _local("living_room_media", "living_room"),
        ],
        displays={
            "kitchen": _display(
                "kitchen",
                ["home", "kitchen_alarm"],
                name="Kitchen",
            ),
            "living_room": _display(
                "living_room",
                ["home", "living_room_media"],
            ),
        },
    )

    updated = library.archive_display_screens(library_document, "kitchen")

    assert "kitchen" not in updated["displays"]
    archived = next(
        screen for screen in updated["screens"] if screen["id"] == "kitchen_alarm"
    )
    assert archived["archived"] is True
    assert archived["archived_from"] == "Kitchen"
    assert archived["owner_display_id"] == "kitchen"
    living = next(
        screen for screen in updated["screens"] if screen["id"] == "living_room_media"
    )
    assert "archived" not in living


def test_promote_clears_owner_and_archive_fields() -> None:
    library_document = _library(
        screens=[
            _local(
                "old_alarm",
                "kitchen",
                archived=True,
                archived_from="Kitchen",
            )
        ],
        displays={},
    )

    updated = library.promote_screen(library_document, "old_alarm")

    screen = updated["screens"][0]
    assert screen["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert "owner_display_id" not in screen
    assert "archived" not in screen
    assert "archived_from" not in screen


def test_promote_rejects_an_already_global_screen() -> None:
    library_document = _library(screens=[_global("home")])

    with pytest.raises(layout.LayoutError, match="already global"):
        library.promote_screen(library_document, "home")


def test_promote_rejects_a_local_navigation_target() -> None:
    library_document = _library(
        screens=[
            _local("bedroom_home", "bedroom", [_navigate_card("bedroom_alarm")]),
            _local("bedroom_alarm", "bedroom"),
        ],
        displays={},
    )
    with pytest.raises(layout.LayoutError, match="global screens"):
        library.promote_screen(library_document, "bedroom_home")


def test_restore_makes_an_archived_screen_local() -> None:
    library_document = _library(
        screens=[
            _global("home"),
            _local(
                "old_alarm",
                "kitchen",
                archived=True,
                archived_from="Kitchen",
            ),
        ],
        displays={"bedroom": _display("bedroom", ["home"], name="Bedroom")},
    )

    updated = library.restore_screen(library_document, "old_alarm", "bedroom")

    screen = next(
        screen for screen in updated["screens"] if screen["id"] == "old_alarm"
    )
    assert screen["scope"] == const.SCREEN_SCOPE_LOCAL
    assert screen["owner_display_id"] == "bedroom"
    assert "archived" not in screen
    assert "archived_from" not in screen


def test_restore_rejects_a_target_from_another_display() -> None:
    library_document = _library(
        screens=[
            _local(
                "old_alarm",
                "kitchen",
                [_navigate_card("kitchen_media")],
                archived=True,
                archived_from="Kitchen",
            ),
            _local("kitchen_media", "kitchen"),
        ],
        displays={"bedroom": _display("bedroom", ["old_alarm"], name="Bedroom")},
    )
    with pytest.raises(layout.LayoutError, match="owned by another display"):
        library.restore_screen(library_document, "old_alarm", "bedroom")


def test_duplicate_creates_global_and_local_copies() -> None:
    card = _relay_card(1)
    library_document = _library(
        screens=[_global("home", [card])],
        displays={"living_room": _display("living_room", ["home"])},
    )

    global_copy, global_id = library.duplicate_screen(library_document, "home")
    assert global_id == "home_copy"
    new_global = next(
        screen for screen in global_copy["screens"] if screen["id"] == global_id
    )
    assert new_global["scope"] == const.SCREEN_SCOPE_GLOBAL
    assert new_global["instances"][0]["id"] != "card_lights"
    assert new_global["instances"][0]["relay"] == 1

    local_copy, local_id = library.duplicate_screen(
        library_document,
        "home",
        const.SCREEN_SCOPE_LOCAL,
        "living_room",
    )
    new_local = next(
        screen for screen in local_copy["screens"] if screen["id"] == local_id
    )
    assert new_local["scope"] == const.SCREEN_SCOPE_LOCAL
    assert new_local["owner_display_id"] == "living_room"


def test_duplicate_screen_rejects_an_unhashable_scope() -> None:
    """A direct caller with a JSON array scope gets LayoutError, not TypeError."""
    library_document = _library(screens=[_global("home")])

    with pytest.raises(layout.LayoutError, match="expected one of"):
        library.duplicate_screen(library_document, "home", [])


def test_delete_screen_repairs_displays_and_archives_when_empty() -> None:
    library_document = _library(
        screens=[
            _global("home", [_navigate_card("rooms")]),
            _global("rooms"),
            _local("kitchen_alarm", "kitchen"),
            _local("kitchen_media", "kitchen"),
        ],
        displays={
            "living_room": _display("living_room", ["home", "rooms"], home="rooms"),
            "kitchen": _display(
                "kitchen",
                ["kitchen_alarm"],
                name="Kitchen",
            ),
        },
    )

    updated = library.delete_screen(library_document, "rooms")

    living = updated["displays"]["living_room"]
    assert living["order"] == ["home"]
    assert living["home"] == "home"
    assert "action" not in updated["screens"][0]["instances"][0]

    # Deleting the only carousel screen removes the display and archives
    # its remaining local screens.
    updated = library.delete_screen(updated, "kitchen_alarm")
    assert "kitchen" not in updated["displays"]
    remaining = {screen["id"]: screen for screen in updated["screens"]}
    assert remaining["kitchen_media"]["archived"] is True
    assert remaining["kitchen_media"]["archived_from"] == "Kitchen"
