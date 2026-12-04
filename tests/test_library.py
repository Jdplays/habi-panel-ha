"""The shared screen library: validation, assembly, migration, and storage."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.habi_panel import const, layout, library
from custom_components.habi_panel.registry import load_registry
from custom_components.habi_panel.session import SessionManager


def _library(
    *,
    screens: list[dict[str, Any]] | None = None,
    displays: dict[str, Any] | None = None,
    revision: int = 0,
) -> dict[str, Any]:
    if screens is None:
        screens = [{"id": "home", "instances": []}]
    return {
        "schema_version": 1,
        "revision": revision,
        "screens": screens,
        "displays": displays or {},
    }


def _display(
    order: list[str] | None = None,
    *,
    home: str = "home",
    return_after: int = const.DEFAULT_RETURN_AFTER,
    header: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "order": order or ["home"],
        "home": home,
        "return_after": return_after,
        "header": header if header is not None else {"enabled": True},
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
            {"id": "home", "instances": []},
            {"id": "rooms", "instances": []},
        ],
        displays={
            "entry-one": _display(
                ["home", "rooms"],
                header={"enabled": True, "title": "Kitchen"},
            )
        },
    )
    library.validate_library(library_document, load_registry())


def test_validate_library_accepts_an_empty_library() -> None:
    library.validate_library(_library(screens=[]), load_registry())


@pytest.mark.parametrize(
    ("library_document", "message"),
    [
        ({"schema_version": 2, "screens": [], "displays": {}}, "expected 1"),
        (
            {
                "schema_version": 1,
                "screens": [],
                "displays": {},
                "extra": True,
            },
            "unknown keys",
        ),
        (
            {"schema_version": 1, "screens": [], "displays": {}, "revision": -1},
            "at least 0",
        ),
        (
            {"schema_version": 1, "screens": {}, "displays": {}},
            "expected a list",
        ),
        (
            {
                "schema_version": 1,
                "screens": [
                    {"id": "home", "instances": []},
                    {"id": "home", "instances": []},
                ],
                "displays": {},
            },
            "duplicate screen id",
        ),
        (
            {
                "schema_version": 1,
                "screens": [
                    {
                        "id": "home",
                        "instances": [{"component": "missing_card"}],
                    }
                ],
                "displays": {},
            },
            "unknown component",
        ),
        (
            {
                "schema_version": 1,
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
        ({"order": ["home"], "home": "home"}, "missing keys"),
        (
            {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "extra": True,
            },
            "unknown keys",
        ),
        (
            {"order": ["missing"], "home": "missing", "return_after": 30},
            "unknown screen",
        ),
        (
            {"order": ["home", "home"], "home": "home", "return_after": 30},
            "duplicate screen",
        ),
        (
            {"order": ["home"], "home": "rooms", "return_after": 30},
            "must be one of",
        ),
        (
            {"order": ["home"], "home": "home", "return_after": 9999},
            "outside",
        ),
        (
            {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"enabled": "yes"},
            },
            "expected a boolean",
        ),
        (
            {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "header": {"widgets": {"sidebar": True}},
            },
            "unknown keys",
        ),
    ],
)
def test_validate_library_rejects_bad_displays(
    display: dict[str, Any], message: str
) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        library.validate_library(
            _library(displays={"entry-one": display}), load_registry()
        )


def test_validate_library_allows_navigate_to_a_screen_outside_the_order() -> None:
    card = {
        "component": "main_light_card",
        "id": "card_light",
        "action": "navigate",
        "action_target": "rooms",
        "x": 24,
        "y": 196,
        "w": 320,
        "h": 148,
    }
    library_document = _library(
        screens=[
            {"id": "home", "instances": [card]},
            {"id": "rooms", "instances": []},
        ],
        displays={"entry-one": _display(["home"], home="home")},
    )
    library.validate_library(library_document, load_registry())


def test_assemble_document_includes_every_screen_and_no_footer() -> None:
    library_document = _library(
        screens=[
            {"id": "home", "instances": []},
            {
                "id": "rooms",
                "instances": [],
                "chrome": {"header": False, "footer": False},
            },
        ],
        displays={
            "entry-one": _display(
                ["home"],
                home="home",
                return_after=0,
                header={"enabled": True, "title": "Kitchen"},
            )
        },
    )
    document = library.assemble_document(library_document, "entry-one", "device-one", 7)

    assert document["schema_version"] == const.LAYOUT_SCHEMA_VERSION
    assert document["revision"] == 7
    assert document["device"] == "device-one"
    assert [screen["id"] for screen in document["screens"]] == ["home", "rooms"]
    assert document["screens"][1]["chrome"] == {"header": False}
    assert document["display"] == {
        "order": ["home"],
        "home": "home",
        "return_after": 0,
    }
    assert document["chrome"] == {"header": {"enabled": True, "title": "Kitchen"}}
    assert document["screens"][0] is not library_document["screens"][0]

    layout.validate_document(document, load_registry(), "device-one")


def test_assemble_document_requires_a_display() -> None:
    with pytest.raises(layout.LayoutError, match="no display"):
        library.assemble_document(_library(), "entry-one", "device-one", 1)


async def test_library_store_roundtrip(hass: HomeAssistant) -> None:
    store = library.LibraryStore(hass)
    assert await store.async_load() is None

    library_document = _library(displays={"entry-one": _display()})
    await store.async_save(library_document)
    assert await store.async_load() == library_document

    await store.async_remove()
    assert await store.async_load() is None


def test_migrate_merges_screens_and_builds_displays() -> None:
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

    migrated = library.migrate_from_panel_documents(documents)

    assert [screen["id"] for screen in migrated["screens"]] == [
        "home",
        "rooms",
        "lights",
    ]
    assert migrated["revision"] == 1

    first = migrated["displays"]["entry-one"]
    assert first == {
        "order": ["home", "rooms"],
        "home": "rooms",
        "return_after": 0,
        "header": first_header,
    }
    second = migrated["displays"]["entry-two"]
    assert second == {
        "order": ["rooms", "lights"],
        "home": "rooms",
        "return_after": const.DEFAULT_RETURN_AFTER,
        # No ``chrome`` and no pinned header: the old panel had no header.
        "header": {"enabled": False},
    }

    # The first document's screen wins the merge.
    assert migrated["screens"][1] == {"id": "rooms", "instances": []}


def test_migrate_caps_screens_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    screen_ids = [f"screen{index}" for index in range(const.MAX_LIBRARY_SCREENS + 2)]
    migrated = library.migrate_from_panel_documents(
        {"entry-one": _panel_document("device-one", screen_ids)}
    )

    assert [screen["id"] for screen in migrated["screens"]] == screen_ids[:8]
    assert migrated["displays"]["entry-one"]["order"] == screen_ids[:8]
    assert "extra screens were dropped" in caplog.text


def test_migrate_ignores_missing_documents() -> None:
    migrated = library.migrate_from_panel_documents(
        {"entry-one": None, "entry-two": _panel_document("device-two", ["home"])}
    )
    assert list(migrated["displays"]) == ["entry-two"]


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

    assert [screen["id"] for screen in library_document["screens"]] == [
        "home",
        "rooms",
        "lights",
    ]
    assert library_document["displays"][paired_panel.entry_id]["home"] == "rooms"
    assert library_document["displays"][second.entry_id]["order"] == [
        "rooms",
        "lights",
    ]
    assert library_document["displays"][second.entry_id]["home"] == "rooms"

    rows = {row["entry_id"]: row for row in result["panels"]}
    assert (
        rows[paired_panel.entry_id]["display"]
        == (library_document["displays"][paired_panel.entry_id])
    )
    assert rows[paired_panel.entry_id]["has_layout"] is True

    # Migration is persisted and is not repeated on the next read.
    assert await library.LibraryStore(hass).async_load() == library_document
    assert (await manager.async_get_library())["library"] == library_document


async def test_save_library_pushes_each_panel_and_resets_ones_without_a_display(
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
        screens=[
            {"id": "home", "instances": []},
            {"id": "rooms", "instances": []},
        ],
        displays={
            paired_panel.entry_id: _display(
                ["home"],
                header={"enabled": True, "title": "Kitchen"},
            ),
            second.entry_id: _display(["home", "rooms"], return_after=0),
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
    assert [screen["id"] for screen in document["screens"]] == ["home", "rooms"]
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
    del without_second["displays"][second.entry_id]
    second_result = await manager.async_save_library(without_second)

    assert second_result["library"]["revision"] == 2
    assert second_result["results"][second.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(second.entry_id) is True

    await hass.async_block_till_done()
    assert events == [{"revision": 1}, {"revision": 2}]
    await conn.close()


async def test_save_library_rejects_invalid_library(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    with pytest.raises(layout.LayoutError, match="expected 1"):
        await manager.async_save_library({"schema_version": 2})

    assert await manager.library_store.async_load() is None


async def test_save_library_prunes_unknown_entry_ids(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    result = await manager.async_save_library(
        _library(
            displays={
                paired_panel.entry_id: _display(),
                "removed-entry": _display(),
            }
        )
    )

    assert list(result["library"]["displays"]) == [paired_panel.entry_id]
    assert set(result["results"]) == {paired_panel.entry_id}


async def test_reset_library_one_then_all(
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

    await manager.async_save_library(
        _library(
            displays={
                paired_panel.entry_id: _display(),
                second.entry_id: _display(),
            }
        )
    )
    assert (await conn.next_message_of_type(const.TYPE_BOOTSTRAP)) is not None

    result = await manager.async_reset_library(second.entry_id)
    assert second.entry_id not in result["library"]["displays"]
    assert paired_panel.entry_id in result["library"]["displays"]
    assert result["results"][second.entry_id]["pushed"] is False
    assert await manager.layout_store.async_is_reset(second.entry_id) is True

    result = await manager.async_reset_library()
    assert result["library"] == library.empty_library()
    assert set(result["results"]) == {paired_panel.entry_id, second.entry_id}
    assert await manager.library_store.async_load() is None

    message = await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert message == {"type": const.TYPE_BOOTSTRAP, "layout": None}
    await conn.close()


async def test_ws_library_roundtrip(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    entry_id = paired_panel.entry_id

    await client.send_json({"id": 1, "type": const.WS_TYPE_LIBRARY_GET})
    first = (await client.receive_json())["result"]
    assert first["library"] == library.empty_library()
    assert first["panels"][0]["display"] is None

    library_document = _library(displays={entry_id: _display()})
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
    assert saved["result"]["panels"][0]["display"] == _display()

    await client.send_json(
        {"id": 3, "type": const.WS_TYPE_LIBRARY_RESET, "entry_id": entry_id}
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


async def test_forget_layout_drops_the_panels_display(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    """Deleting a pairing must not leave a display in the shared library."""
    manager = _manager(hass)
    await manager.async_save_library(
        _library(displays={paired_panel.entry_id: _display()})
    )
    events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        const.EVENT_LIBRARY_UPDATED, lambda event: events.append(dict(event.data))
    )

    await manager.async_forget_layout(paired_panel)

    stored = await manager.library_store.async_load()
    assert stored is not None
    assert stored["displays"] == {}
    assert await manager.async_get_layout(paired_panel) is None
    await hass.async_block_till_done()
    assert events == [{"revision": stored["revision"]}]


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

    assert migrated["displays"]["entry-one"]["header"] == library.default_header()
    assert migrated["screens"][0].get("chrome") is None
    assert migrated["screens"][1]["chrome"] == {"header": False}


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

    assert migrated["displays"]["entry-one"]["order"] == [
        "rooms",
        "home",
        "lights",
    ]
    assert migrated["displays"]["entry-one"]["home"] == "home"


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

    assembled = library.assemble_document(migrated, "entry-one", "device-one", 1)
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

    display = migrated["displays"]["entry-one"]
    assert display["home"] == "home"
    assert display["return_after"] == const.DEFAULT_RETURN_AFTER


async def test_save_library_uses_each_displays_header(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    add_paired_panel,
    panel_identity_factory,
) -> None:
    """Every panel gets its own header and display, but the full library."""
    manager = _manager(hass)
    second = await add_paired_panel(await panel_identity_factory())

    await manager.async_save_library(
        _library(
            screens=[
                {"id": "home", "instances": []},
                {"id": "rooms", "instances": []},
            ],
            displays={
                paired_panel.entry_id: _display(
                    ["home"],
                    header={"enabled": True, "title": "Kitchen"},
                ),
                second.entry_id: _display(
                    ["home", "rooms"],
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

    other = await manager.async_get_layout(second)
    assert other is not None
    assert other["chrome"] == {"header": {"enabled": False}}
    assert other["display"]["return_after"] == 0
    assert [screen["id"] for screen in other["screens"]] == ["home", "rooms"]


async def test_save_library_advances_the_panel_revision(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(displays={paired_panel.entry_id: _display()})

    first = await manager.async_save_library(library_document)
    second = await manager.async_save_library(copy.deepcopy(library_document))

    assert first["library"]["revision"] == 1
    assert first["results"][paired_panel.entry_id]["revision"] == 1
    assert second["library"]["revision"] == 2
    assert second["results"][paired_panel.entry_id]["revision"] == 2
    assert (await manager.async_get_layout(paired_panel))["revision"] == 2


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


async def test_save_library_normalizes_a_missing_header(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    manager = _manager(hass)
    library_document = _library(
        displays={
            paired_panel.entry_id: {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
            }
        }
    )

    result = await manager.async_save_library(library_document)

    display = result["library"]["displays"][paired_panel.entry_id]
    assert display["header"] == library.default_header()
    document = await manager.async_get_layout(paired_panel)
    assert document is not None
    assert document["chrome"]["header"] == library.default_header()


def test_migrate_repairs_dropped_targets_and_duplicate_card_ids() -> None:
    """Merging past the cap must not produce a library its own validator rejects."""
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
        f"s{index}" for index in range(8)
    ]
    repaired = migrated["screens"][7]["instances"][0]
    assert repaired["id"] != "card_dup"
    assert "action" not in repaired
    assert "action_target" not in repaired
    # The merged library is valid, so it can be persisted and published.
    library.validate_library(migrated, load_registry())
