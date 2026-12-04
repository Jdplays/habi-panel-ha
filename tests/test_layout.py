"""Layout document validation, encoding, and per-panel storage."""

from __future__ import annotations

import hashlib
import json

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import const, layout
from custom_components.habi_panel.registry import (
    BindingSlot,
    Component,
    Registry,
    Subject,
    load_registry,
)

DEVICE_ID = "2f1c5a7e-6b0d-4c3a-9f11-8a2d4e6b7c90"


def _registry() -> Registry:
    """A small registry with chrome, a card with slots, and a modal."""
    header = Component(
        name="context_header",
        factory="context_header_create",
        placeable=True,
        pinned=True,
        icon="mdi:page-layout-header",
        bindings=(),
        default_size=(720, 184),
        min_size=(720, 184),
        max_size=(720, 184),
    )
    dock = Component(
        name="navigation_dock",
        factory="navigation_dock_create",
        placeable=True,
        pinned=True,
        icon="mdi:dock-bottom",
        bindings=(),
        default_size=(720, 92),
        min_size=(720, 92),
        max_size=(720, 92),
    )
    card = Component(
        name="main_light_card",
        factory="main_light_card_create",
        placeable=True,
        pinned=False,
        icon="mdi:lightbulb",
        bindings=(
            BindingSlot("on", "int"),
            BindingSlot("brightness", "int"),
            BindingSlot("label", "string"),
        ),
        default_size=(672, 148),
        min_size=(320, 120),
        max_size=(672, 244),
    )
    modal = Component(
        name="light_controls",
        factory="light_controls_create",
        placeable=False,
        pinned=False,
        icon="mdi:lightbulb",
        bindings=(),
    )
    return Registry(
        schema_version=1,
        version="0.1.0",
        components={
            component.name: component for component in (header, dock, card, modal)
        },
        subjects={
            "lights_on": Subject("lights_on", "int"),
            "brightness": Subject("brightness", "int"),
            "room_name": Subject("room_name", "string"),
        },
    )


def _card(**overrides: object) -> dict[str, object]:
    instance: dict[str, object] = {
        "component": "main_light_card",
        "x": 24,
        "y": 196,
        "w": 672,
        "h": 148,
        "bindings": {"on": "lights_on", "brightness": "brightness"},
    }
    instance.update(overrides)
    return instance


def _document(*, device: str = DEVICE_ID, **overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schema_version": 1,
        "revision": 1,
        "device": device,
        "screens": [
            {
                "id": "home",
                "instances": [
                    {"component": "context_header", "pinned": True},
                    _card(),
                    {"component": "navigation_dock", "pinned": True},
                ],
            }
        ],
    }
    document.update(overrides)
    return document


def test_vendored_registry_loads() -> None:
    registry = load_registry()
    assert registry.version == "1.0.0"
    assert registry.component("context_header") is not None
    assert registry.subject("brightness") is not None
    assert registry.component("context_header").pinned is True


def test_valid_document() -> None:
    layout.validate_document(_document(), _registry(), DEVICE_ID)


def test_rejects_unknown_component() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(component="missing_card")
    with pytest.raises(layout.LayoutError, match="unknown component"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_non_placeable_component() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(component="light_controls")
    with pytest.raises(layout.LayoutError, match="not placeable"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_wrong_device() -> None:
    with pytest.raises(layout.LayoutError, match="does not match this panel"):
        layout.validate_document(_document(device="other"), _registry(), DEVICE_ID)


@pytest.mark.parametrize(("field", "value"), [("schema_version", 99), ("revision", 0)])
def test_rejects_bad_header(field: str, value: int) -> None:
    document = _document()
    document[field] = value
    with pytest.raises(layout.LayoutError):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_unknown_keys() -> None:
    document = _document()
    document["extra"] = True
    with pytest.raises(layout.LayoutError, match="unknown keys"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_too_many_screens() -> None:
    screens = [
        {"id": f"screen{i}", "instances": []}
        for i in range(const.MAX_LAYOUT_SCREENS + 1)
    ]
    with pytest.raises(layout.LayoutError, match="more than 8 screens"):
        layout.validate_document(_document(screens=screens), _registry(), DEVICE_ID)


def test_rejects_too_many_instances() -> None:
    instances = [{"component": "context_header", "pinned": True}] * (
        const.MAX_LAYOUT_INSTANCES + 1
    )
    document = _document(screens=[{"id": "home", "instances": instances}])
    with pytest.raises(layout.LayoutError, match="more than 24 instances"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_duplicate_screen_ids() -> None:
    screen = _document()["screens"][0]
    with pytest.raises(layout.LayoutError, match="duplicate screen id"):
        layout.validate_document(
            _document(screens=[screen, screen]), _registry(), DEVICE_ID
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"x": 700}, "does not fit on the screen"),
        ({"y": -1}, "outside"),
        ({"w": 100}, "outside"),
        ({"h": 300}, "outside"),
    ],
)
def test_rejects_out_of_bounds(changes: dict[str, object], message: str) -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(**changes)
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_unknown_binding_slot() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(bindings={"nope": "lights_on"})
    with pytest.raises(layout.LayoutError, match="slot is not declared"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_binding_type_mismatch() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(bindings={"on": "room_name"})
    with pytest.raises(layout.LayoutError, match="does not match slot type"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_unknown_binding_subject() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card(bindings={"on": "missing_subject"})
    with pytest.raises(layout.LayoutError, match="unknown subject"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_pinned_flag_mismatch() -> None:
    document = _document()
    document["screens"][0]["instances"][0] = {
        "component": "context_header",
        "pinned": False,
    }
    with pytest.raises(layout.LayoutError, match="is pinned in the registry"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_oversized_document() -> None:
    instances = [_card()] * const.MAX_LAYOUT_INSTANCES
    screens = [
        {"id": f"screen{i}", "instances": instances}
        for i in range(const.MAX_LAYOUT_SCREENS)
    ]
    with pytest.raises(layout.LayoutError, match="larger than"):
        layout.validate_document(_document(screens=screens), _registry(), DEVICE_ID)


def test_accepts_global_chrome_and_screen_overrides() -> None:
    document = _document(
        chrome={
            "header": {"enabled": True, "title": "Kitchen"},
            "footer": {
                "enabled": True,
                "tabs": [{"label": "Home", "target": "home"}],
            },
        },
        screens=[
            {
                "id": "home",
                "chrome": {"header": False},
                "instances": [_card()],
            }
        ],
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


def test_accepts_header_widgets_and_footer_icons() -> None:
    document = _document(
        chrome={
            "header": {
                "enabled": True,
                "title": "Kitchen",
                "widgets": {
                    "title": True,
                    "clock": False,
                    "inside": True,
                    "weather": False,
                    "back": False,
                    "panel": True,
                    "notifications": False,
                    "timers": True,
                },
            },
            "footer": {
                "enabled": True,
                "tabs": [
                    {"label": "Home", "target": "home", "icon": "home"},
                ],
            },
        }
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


def test_accepts_empty_chrome_and_hidden_screen_chrome() -> None:
    document = _document(
        chrome={
            "header": {"enabled": False},
            "footer": {"enabled": False, "tabs": []},
        },
        screens=[
            {
                "id": "home",
                "chrome": {"header": False, "footer": False},
                "instances": [],
            }
        ],
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


@pytest.mark.parametrize(
    ("chrome", "message"),
    [
        ({"header": {"enabled": "yes"}}, "expected a boolean"),
        ({"header": {"title": "x" * (const.MAX_CARD_TEXT + 1)}}, "longer than"),
        ({"footer": {"enabled": 1}}, "expected a boolean"),
        ({"footer": {"tabs": "home"}}, "expected a list"),
        (
            {"footer": {"tabs": [{"label": "Home"}]}},
            "expected a non-empty string",
        ),
        (
            {"footer": {"tabs": [{"label": "Home", "target": "missing"}]}},
            "unknown screen",
        ),
        (
            {
                "footer": {
                    "tabs": [
                        {"label": f"Tab {index}", "target": "home"}
                        for index in range(const.MAX_CHROME_TABS + 1)
                    ]
                }
            },
            "more than",
        ),
        ({"header": {"other": True}}, "unknown keys"),
        ({"header": {"widgets": {"clock": "yes"}}}, "expected a boolean"),
        ({"header": {"widgets": {"sidebar": True}}}, "unknown keys"),
        (
            {
                "footer": {
                    "tabs": [{"label": "Home", "target": "home", "icon": "Not Valid"}]
                }
            },
            "lowercase letters",
        ),
        (
            {
                "footer": {
                    "tabs": [
                        {
                            "label": "Home",
                            "target": "home",
                            "icon": "x" * (const.MAX_CHROME_ICON + 1),
                        }
                    ]
                }
            },
            "longer than",
        ),
    ],
)
def test_rejects_bad_chrome(chrome: dict[str, object], message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(_document(chrome=chrome), _registry(), DEVICE_ID)


def test_rejects_screen_chrome_that_is_not_an_object() -> None:
    document = _document(screens=[{"id": "home", "chrome": "on", "instances": []}])
    with pytest.raises(layout.LayoutError, match="expected an object"):
        layout.validate_document(document, _registry(), DEVICE_ID)


@pytest.mark.parametrize("chrome", [{"header": "on"}, {"footer": 1}])
def test_rejects_bad_screen_chrome_flags(chrome: dict[str, object]) -> None:
    document = _document(screens=[{"id": "home", "chrome": chrome, "instances": []}])
    with pytest.raises(layout.LayoutError, match="expected a boolean"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_unknown_screen_chrome_key() -> None:
    document = _document(
        screens=[{"id": "home", "chrome": {"sidebar": True}, "instances": []}]
    )
    with pytest.raises(layout.LayoutError, match="unknown keys"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_bootstrap_checksum_covers_the_layout_bytes() -> None:
    document = _document()
    text = layout.encode_bootstrap(document)
    envelope = json.loads(text)

    assert envelope["type"] == const.TYPE_BOOTSTRAP
    assert (
        envelope["checksum"]
        == hashlib.sha256(layout.encode_document(document)).hexdigest()
    )

    marker = '"layout":'
    layout_text = text[text.index(marker) + len(marker) : -1]
    assert layout_text == layout.encode_document(document).decode("utf-8")


def test_reset_envelope_has_no_layout() -> None:
    assert json.loads(layout.encode_reset()) == {
        "type": const.TYPE_BOOTSTRAP,
        "layout": None,
    }


async def test_layout_store_roundtrip(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    store = layout.LayoutStore(hass)
    entry_id = paired_panel.entry_id
    assert await store.async_load(entry_id) is None

    document = _document(device=paired_panel.data[const.CONF_DEVICE_ID])
    await store.async_save(entry_id, document)
    assert await store.async_load(entry_id) == document

    await store.async_remove(entry_id)
    assert await store.async_load(entry_id) is None


def _card_with(**overrides: object) -> dict[str, object]:
    return _card(**{"id": "card_light", **overrides})


def test_accepts_card_metadata() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card_with(
        entity="light.kitchen",
        title="Kitchen lights",
        subtitle="",
        action="toggle",
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"id": None, "entity": "light.kitchen"}, "card fields require an id"),
        ({"entity": "sensor.temperature"}, "expects"),
        ({"action": "explode"}, "expected one of"),
        ({"entity": None, "action": "toggle"}, "requires an entity"),
        ({"action": "navigate"}, "required for a navigate action"),
        ({"action_target": "rooms"}, "only valid for a navigate action"),
        ({"title": "x" * (const.MAX_CARD_TEXT + 1)}, "longer than"),
        ({"id": "bad id"}, "use only letters"),
        ({"action": "popup", "popup": []}, "expected one of"),
        ({"action": "popup", "popup": {}}, "expected one of"),
    ],
)
def test_rejects_bad_card_metadata(changes: dict[str, object], message: str) -> None:
    document = _document()
    instance = _card_with(entity="light.kitchen")
    instance.update(changes)
    document["screens"][0]["instances"][1] = instance
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_navigate_to_unknown_screen() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card_with(
        action="navigate", action_target="missing"
    )
    with pytest.raises(layout.LayoutError, match="unknown screen"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_duplicate_card_ids() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card_with(entity="light.kitchen")
    document["screens"][0]["instances"].append(
        _card_with(x=24, y=364, h=120, entity="light.kitchen")
    )
    with pytest.raises(layout.LayoutError, match="duplicate card id"):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_rejects_service_action_on_a_sensor() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card_with(
        entity="sensor.temperature", action="toggle"
    )
    with pytest.raises(layout.LayoutError):
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_relay_is_library_only_and_allows_a_service_action() -> None:
    document = _document()
    document["screens"][0]["instances"][1] = _card_with(relay=1, action="toggle")

    # A panel document never carries the library-only relay index.
    with pytest.raises(layout.LayoutError, match="only valid in the screen library"):
        layout.validate_document(document, _registry(), DEVICE_ID)

    layout.validate_document(
        document,
        _registry(),
        DEVICE_ID,
        allow_relay=True,
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"relay": 0}, "1..2"),
        ({"relay": 3}, "1..2"),
        ({"relay": True}, "1..2"),
        ({"relay": "1"}, "1..2"),
        ({"relay": None}, "1..2"),
        ({"entity": "light.kitchen"}, "cannot be combined with an entity"),
    ],
)
def test_rejects_bad_relay_cards(changes: dict[str, object], message: str) -> None:
    document = _document()
    instance = _card_with(relay=1, action="toggle")
    instance.update(changes)
    document["screens"][0]["instances"][1] = instance
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(
            document,
            _registry(),
            DEVICE_ID,
            allow_relay=True,
        )


def _display_document(**overrides: object) -> dict[str, object]:
    """A two-screen document (home, rooms) for display/carousel tests."""
    document = _document()
    document["screens"].append({"id": "rooms", "instances": []})
    document.update(overrides)
    return document


def test_accepts_display_order_and_bounds() -> None:
    for return_after in (0, 30, const.MAX_RETURN_AFTER):
        document = _display_document(
            display={
                "order": ["home", "rooms"],
                "home": "home",
                "return_after": return_after,
            }
        )
        layout.validate_document(document, _registry(), DEVICE_ID)


def test_accepts_display_order_subset_of_screens() -> None:
    document = _display_document(
        display={"order": ["rooms"], "home": "rooms", "return_after": 30}
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


def test_accepts_legacy_footer_alongside_display() -> None:
    document = _display_document(
        chrome={
            "header": {"enabled": True},
            "footer": {
                "enabled": True,
                "tabs": [{"label": "Home", "target": "home"}],
            },
        },
        display={"order": ["home", "rooms"], "home": "home", "return_after": 30},
    )
    layout.validate_document(document, _registry(), DEVICE_ID)


def test_display_defaults_are_derived_from_screen_order() -> None:
    assert layout.resolve_display(None, ["home", "rooms"]) == {
        "order": ["home", "rooms"],
        "home": "home",
        "return_after": const.DEFAULT_RETURN_AFTER,
    }
    assert layout.resolve_display({}, ["rooms", "home"]) == {
        "order": ["rooms", "home"],
        "home": "home",
        "return_after": const.DEFAULT_RETURN_AFTER,
    }
    assert layout.resolve_display({"order": ["rooms"]}, ["home", "rooms"]) == {
        "order": ["rooms"],
        "home": "rooms",
        "return_after": const.DEFAULT_RETURN_AFTER,
    }


@pytest.mark.parametrize(
    ("display", "message"),
    [
        (
            {"order": [], "home": "home", "return_after": 30},
            "non-empty list",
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
            {"order": ["home"], "home": "home", "return_after": -1},
            "outside",
        ),
        (
            {"order": ["home"], "home": "home", "return_after": 3601},
            "outside",
        ),
        (
            {"order": ["home"], "home": "home", "return_after": "30"},
            "expected an integer",
        ),
        (
            {"order": ["home"], "home": "home", "return_after": True},
            "expected an integer",
        ),
        (
            {
                "order": ["home"],
                "home": "home",
                "return_after": 30,
                "extra": True,
            },
            "unknown keys",
        ),
        (["home"], "expected an object"),
        (
            {"order": "home", "home": "home", "return_after": 30},
            "expected a list",
        ),
        (
            {"order": ["home"], "home": 1, "return_after": 30},
            "expected a non-empty string",
        ),
        (
            {"order": ["home"], "home": "home", "return_after": 30.0},
            "expected an integer",
        ),
    ],
)
def test_rejects_bad_display(display: object, message: str) -> None:
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(
            _display_document(display=display), _registry(), DEVICE_ID
        )


def test_rejects_display_order_longer_than_the_screen_cap() -> None:
    screen_ids = [f"screen{index}" for index in range(const.MAX_LAYOUT_SCREENS + 1)]

    with pytest.raises(layout.LayoutError, match="more than"):
        layout.resolve_display({"order": screen_ids}, screen_ids)


@pytest.mark.parametrize(
    ("display", "message"),
    [
        (None, "expected an object"),
        ({"home": "home"}, "required when display is present"),
        ({"order": ["home"]}, "required when display is present"),
    ],
)
def test_rejects_partial_or_null_display(display: object, message: str) -> None:
    """A present display must match what the panel parses, not a default."""
    with pytest.raises(layout.LayoutError, match=message):
        layout.validate_document(
            _display_document(display=display), _registry(), DEVICE_ID
        )


def test_strip_legacy_chrome_removes_footer_and_pinned_chrome() -> None:
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": DEVICE_ID,
        "chrome": {
            "header": {"enabled": True},
            "footer": {"enabled": True, "tabs": []},
        },
        "screens": [
            {
                "id": "home",
                "instances": [
                    {"component": "context_header", "pinned": True},
                    {"component": "navigation_dock", "pinned": True},
                ],
                "chrome": {"header": False, "footer": False},
            }
        ],
    }

    clean = layout.strip_legacy_chrome(document)

    assert "footer" not in clean["chrome"]
    assert clean["screens"][0]["instances"] == []
    assert clean["screens"][0]["chrome"] == {"header": False}
    # The caller's document is not mutated.
    assert "footer" in document["chrome"]
    assert len(document["screens"][0]["instances"]) == 2


def test_strip_legacy_chrome_keeps_pinned_header_without_chrome() -> None:
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": DEVICE_ID,
        "screens": [
            {
                "id": "home",
                "instances": [
                    {"component": "context_header", "pinned": True},
                    {"component": "navigation_dock", "pinned": True},
                ],
            }
        ],
    }

    clean = layout.strip_legacy_chrome(document)

    # The legacy header is real; the dock is always ignored.
    assert clean["screens"][0]["instances"] == [
        {"component": "context_header", "pinned": True}
    ]
