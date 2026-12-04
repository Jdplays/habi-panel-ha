"""The layout document: validation, encoding, and storage.

Canonical format: ``docs/ha-integration.md`` -> "The layout document".
The panel is the authority on apply; this module enforces the same rules
on save so a bad document never leaves Home Assistant.

The checksum is defined over the exact UTF-8 bytes of the ``layout``
value as sent. :func:`encode_bootstrap` splices the pre-encoded document
into the envelope, so neither side needs a canonical JSON encoder.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Sequence
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import cards, const
from .registry import Registry

TOP_LEVEL_KEYS = frozenset(
    {"schema_version", "revision", "device", "chrome", "display", "screens"}
)
SCREEN_KEYS = frozenset({"id", "instances", "chrome"})
CHROME_KEYS = frozenset({"header", "footer"})
DISPLAY_KEYS = frozenset({"order", "home", "return_after"})
CHROME_HEADER_KEYS = frozenset(
    {
        "enabled",
        "title",
        "widgets",
        "weather_entity",
        "indoor_entity",
        "outdoor_entity",
    }
)
CHROME_HEADER_WIDGETS = frozenset(const.CHROME_HEADER_WIDGETS)
CHROME_FOOTER_KEYS = frozenset({"enabled", "tabs"})
CHROME_TAB_KEYS = frozenset({"label", "target", "icon"})
SCREEN_CHROME_KEYS = frozenset({"header", "footer"})
CHROME_ICON = re.compile(r"^[a-z][a-z0-9_]*$")
INSTANCE_KEYS = frozenset(
    {
        "component",
        "pinned",
        "x",
        "y",
        "w",
        "h",
        "bindings",
        "id",
        "entity",
        "title",
        "subtitle",
        "action",
        "action_target",
        "popup",
        "popup_entity",
        "relay",
    }
)
CARD_KEYS = frozenset(
    {
        "id",
        "entity",
        "title",
        "subtitle",
        "action",
        "action_target",
        "popup",
        "popup_entity",
        "relay",
    }
)
MAX_SCREEN_ID = 32


class LayoutError(ValueError):
    """A layout document violates the canonical format."""


def _fail(path: str, message: str) -> None:
    raise LayoutError(f"{path}: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(path, "expected a non-empty string")
    return value


def _int(value: Any, path: str) -> int:
    if not _is_int(value):
        _fail(path, "expected an integer")
    return value


def _card_text(value: Any, path: str) -> str:
    if not isinstance(value, str):
        _fail(path, "expected a string")
    if len(value) > const.MAX_CARD_TEXT:
        _fail(path, f"longer than {const.MAX_CARD_TEXT} characters")
    return value


def _check_keys(mapping: dict[str, Any], allowed: frozenset[str], path: str) -> None:
    unknown = set(mapping) - allowed
    if unknown:
        _fail(path, f"unknown keys {sorted(unknown)}")


def _boolean(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        _fail(path, "expected a boolean")
    return value


def _validate_screen_chrome(chrome: Any, path: str) -> None:
    """Per-screen chrome overrides: false removes the chrome on this screen."""
    if not isinstance(chrome, dict):
        _fail(path, "expected an object")
    _check_keys(chrome, SCREEN_CHROME_KEYS, path)
    for key in SCREEN_CHROME_KEYS & chrome.keys():
        _boolean(chrome[key], f"{path}.{key}")


def validate_header(header: Any, path: str) -> None:
    """Validate the shared header object shape (used by documents and library)."""
    if not isinstance(header, dict):
        _fail(path, "expected an object")
    _check_keys(header, CHROME_HEADER_KEYS, path)
    if "enabled" in header:
        _boolean(header["enabled"], f"{path}.enabled")
    if "title" in header:
        _card_text(header["title"], f"{path}.title")
    widgets = header.get("widgets")
    if widgets is not None:
        if not isinstance(widgets, dict):
            _fail(f"{path}.widgets", "expected an object")
        _check_keys(widgets, CHROME_HEADER_WIDGETS, f"{path}.widgets")
        for name, visible in widgets.items():
            _boolean(visible, f"{path}.widgets.{name}")
    for key, domain in (
        ("weather_entity", "weather"),
        ("indoor_entity", "sensor"),
        ("outdoor_entity", "sensor"),
    ):
        value = header.get(key)
        if value is None:
            continue
        entity = _string(value, f"{path}.{key}")
        if len(entity) > const.MAX_ENTITY_ID:
            _fail(
                f"{path}.{key}",
                f"longer than {const.MAX_ENTITY_ID} characters",
            )
        if not cards.ENTITY_ID.match(entity):
            _fail(
                f"{path}.{key}",
                "expected a Home Assistant entity id",
            )
        if entity.split(".", 1)[0] != domain:
            _fail(f"{path}.{key}", f"expected a {domain} entity")


def _validate_chrome(chrome: Any, path: str, screen_ids: set[str]) -> None:
    """The panel-wide header and footer configuration.

    ``chrome.footer`` is legacy-only: old documents may carry it and it is
    still validated, but the panel never renders a footer and HA never
    emits one.
    """
    if not isinstance(chrome, dict):
        _fail(path, "expected an object")
    _check_keys(chrome, CHROME_KEYS, path)

    header = chrome.get("header")
    if header is not None:
        validate_header(header, f"{path}.header")

    footer = chrome.get("footer")
    if footer is None:
        return
    if not isinstance(footer, dict):
        _fail(f"{path}.footer", "expected an object")
    _check_keys(footer, CHROME_FOOTER_KEYS, f"{path}.footer")
    if "enabled" in footer:
        _boolean(footer["enabled"], f"{path}.footer.enabled")

    tabs = footer.get("tabs")
    if tabs is None:
        return
    if not isinstance(tabs, list):
        _fail(f"{path}.footer.tabs", "expected a list")
    if len(tabs) > const.MAX_CHROME_TABS:
        _fail(
            f"{path}.footer.tabs",
            f"more than {const.MAX_CHROME_TABS} tabs",
        )
    for index, tab in enumerate(tabs):
        tab_path = f"{path}.footer.tabs[{index}]"
        if not isinstance(tab, dict):
            _fail(tab_path, "expected an object")
        _check_keys(tab, CHROME_TAB_KEYS, tab_path)
        label = _string(tab.get("label"), f"{tab_path}.label")
        if len(label) > const.MAX_CHROME_TAB_LABEL:
            _fail(
                f"{tab_path}.label",
                f"longer than {const.MAX_CHROME_TAB_LABEL} characters",
            )
        target = _string(tab.get("target"), f"{tab_path}.target")
        if target not in screen_ids:
            _fail(f"{tab_path}.target", f"unknown screen {target!r}")
        if "icon" in tab:
            icon = _string(tab["icon"], f"{tab_path}.icon")
            if len(icon) > const.MAX_CHROME_ICON:
                _fail(
                    f"{tab_path}.icon",
                    f"longer than {const.MAX_CHROME_ICON} characters",
                )
            if not CHROME_ICON.match(icon):
                _fail(f"{tab_path}.icon", "use only lowercase letters, digits or '_'")


def resolve_display(
    display: Any,
    screen_order: Sequence[str],
    path: str = "display",
) -> dict[str, Any]:
    """Return a complete display object, applying defaults for absent fields.

    A ``display`` is optional in old documents. When it is absent (or a
    field is omitted) the panel derives the carousel from document order:
    ``order`` is every screen id, ``home`` is ``"home"`` when present else
    the first screen, and ``return_after`` is the default.
    """
    if display is None:
        display = {}
    if not isinstance(display, dict):
        _fail(path, "expected an object")
    _check_keys(display, DISPLAY_KEYS, path)

    order = display.get("order")
    if order is None:
        order = list(screen_order)
    else:
        if not isinstance(order, list):
            _fail(f"{path}.order", "expected a list")
        if not order:
            _fail(f"{path}.order", "expected a non-empty list")
        if len(order) > const.MAX_LAYOUT_SCREENS:
            _fail(
                f"{path}.order",
                f"more than {const.MAX_LAYOUT_SCREENS} screens",
            )
        seen: set[str] = set()
        for index, screen_id in enumerate(order):
            item_path = f"{path}.order[{index}]"
            screen_id = _string(screen_id, item_path)
            if screen_id not in screen_order:
                _fail(item_path, f"unknown screen {screen_id!r}")
            if screen_id in seen:
                _fail(item_path, f"duplicate screen {screen_id!r}")
            seen.add(screen_id)
        order = list(order)

    if not order:
        _fail(f"{path}.order", "expected a non-empty list")

    home = display.get("home")
    if home is None:
        home = "home" if "home" in order else order[0]
    else:
        home = _string(home, f"{path}.home")
        if home not in order:
            _fail(f"{path}.home", "must be one of display.order")

    return_after = display.get("return_after")
    if return_after is None:
        return_after = const.DEFAULT_RETURN_AFTER
    else:
        return_after = _int(return_after, f"{path}.return_after")
        if not 0 <= return_after <= const.MAX_RETURN_AFTER:
            _fail(
                f"{path}.return_after",
                f"outside 0..{const.MAX_RETURN_AFTER}",
            )

    return {"order": order, "home": home, "return_after": return_after}


def validate_display(
    display: Any,
    screen_order: Sequence[str],
    path: str = "display",
) -> None:
    """Raise :class:`LayoutError` unless ``display`` is valid for the screens."""
    resolve_display(display, screen_order, path)


def strip_legacy_chrome(document: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with the removed footer and superseded pinned chrome.

    The footer is legacy-only. When a document carries ``chrome`` the panel
    builds the header itself, so pinned ``context_header``/``navigation_dock``
    instances are redundant and should not consume document bytes or instance
    slots. A truly legacy document without ``chrome`` keeps its pinned header
    (there is no document-level header to replace it).
    """
    clean = copy.deepcopy(document)
    chrome = clean.get("chrome")
    has_chrome = isinstance(chrome, dict)
    if has_chrome:
        chrome.pop("footer", None)

    screens = clean.get("screens")
    if not isinstance(screens, list):
        return clean
    for screen in screens:
        if not isinstance(screen, dict):
            continue
        screen_chrome = screen.get("chrome")
        if isinstance(screen_chrome, dict):
            screen_chrome.pop("footer", None)
            if not screen_chrome:
                screen.pop("chrome", None)
        instances = screen.get("instances")
        if isinstance(instances, list):
            screen["instances"] = [
                instance
                for instance in instances
                if not (
                    isinstance(instance, dict)
                    and (
                        instance.get("component") == "navigation_dock"
                        or (
                            has_chrome and instance.get("component") == "context_header"
                        )
                    )
                )
            ]
    return clean


def _check_size_pair(
    component_name: str,
    values: tuple[int, int],
    low: tuple[int, int] | None,
    high: tuple[int, int] | None,
    path: str,
) -> None:
    if low is None or high is None:
        _fail(path, f"{component_name} has no size range in the registry")
    width, height = values
    if not (low[0] <= width <= high[0] and low[1] <= height <= high[1]):
        _fail(
            path,
            f"{component_name} size {width}x{height} is outside "
            f"{low[0]}x{low[1]}..{high[0]}x{high[1]}",
        )


def _validate_card_fields(
    instance: dict[str, Any],
    component: str,
    path: str,
    screen_ids: set[str],
    *,
    allow_relay: bool = False,
) -> None:
    """Validate the editor-managed card metadata."""
    present = CARD_KEYS & instance.keys()
    if not present:
        return

    card_id = instance.get("id")
    if card_id is None:
        _fail(path, "card fields require an id")
    card_id = _string(card_id, f"{path}.id")
    if len(card_id) > const.MAX_CARD_ID:
        _fail(f"{path}.id", f"longer than {const.MAX_CARD_ID} characters")
    if not card_id.replace("_", "").replace("-", "").isalnum():
        _fail(f"{path}.id", "use only letters, digits, '_' or '-'")

    supported = cards.card_supports_entity(component)
    if not supported:
        _fail(f"{path}.id", f"{component!r} does not support card data")
    domains = cards.ENTITY_DOMAINS[component]

    entity = instance.get("entity")
    if entity is not None:
        entity = _string(entity, f"{path}.entity")
        if len(entity) > const.MAX_ENTITY_ID:
            _fail(f"{path}.entity", f"longer than {const.MAX_ENTITY_ID} characters")
        if not cards.ENTITY_ID.match(entity):
            _fail(f"{path}.entity", "expected a Home Assistant entity id")
        domain = entity.split(".", 1)[0]
        if domain not in domains:
            _fail(
                f"{path}.entity",
                f"{component!r} expects {' or '.join(sorted(domains))}",
            )

    relay = instance.get("relay")
    if "relay" in instance:
        if not allow_relay:
            _fail(f"{path}.relay", "only valid in the screen library")
        if component != "main_light_card":
            _fail(f"{path}.relay", "only valid on a main_light_card")
        if not _is_int(relay) or not 1 <= relay <= const.MAX_BUILTIN_RELAYS:
            _fail(
                f"{path}.relay",
                f"expected an integer 1..{const.MAX_BUILTIN_RELAYS}",
            )
        if entity is not None:
            _fail(f"{path}.relay", "cannot be combined with an entity")

    for key in ("title", "subtitle"):
        if key in instance:
            _card_text(instance[key], f"{path}.{key}")

    action = instance.get("action", "none")
    if not isinstance(action, str) or action not in cards.CARD_ACTIONS:
        _fail(
            f"{path}.action",
            f"expected one of {sorted(cards.CARD_ACTIONS)}",
        )
    if action in cards.SERVICE_ACTIONS:
        if entity is None and relay is None:
            _fail(f"{path}.action", f"{action!r} requires an entity")
        if entity is not None:
            domain = entity.split(".", 1)[0]
            if domain not in cards.CONTROL_DOMAINS:
                _fail(
                    f"{path}.action",
                    f"{action!r} cannot control a {domain} entity",
                )

    popup = instance.get("popup")
    popup_entity = instance.get("popup_entity")
    if popup_entity is not None:
        popup_entity = _string(popup_entity, f"{path}.popup_entity")
        if len(popup_entity) > const.MAX_ENTITY_ID:
            _fail(
                f"{path}.popup_entity",
                f"longer than {const.MAX_ENTITY_ID} characters",
            )
        if not cards.ENTITY_ID.match(popup_entity):
            _fail(
                f"{path}.popup_entity",
                "expected a Home Assistant entity id",
            )
        if popup_entity.split(".", 1)[0] != "climate":
            _fail(f"{path}.popup_entity", "expected a climate entity")

    if action == "popup":
        if not isinstance(popup, str) or popup not in cards.POPUP_TYPES:
            _fail(
                f"{path}.popup",
                f"expected one of {sorted(cards.POPUP_TYPES)}",
            )
        if component != "heating_card":
            _fail(f"{path}.popup", "only a heating card can open this popup")
        # A popup may be left without a control entity: the editor can
        # still show and publish the overlay as a preview using the
        # compiled-in demo values.
    elif popup is not None:
        _fail(f"{path}.popup", "only valid for a popup action")
    if action != "popup" and popup_entity is not None:
        _fail(f"{path}.popup_entity", "only valid for a popup action")

    target = instance.get("action_target")
    if action == "navigate":
        if target is None:
            _fail(f"{path}.action_target", "required for a navigate action")
        target = _string(target, f"{path}.action_target")
        if target not in screen_ids:
            _fail(f"{path}.action_target", f"unknown screen {target!r}")
    elif target is not None:
        _fail(f"{path}.action_target", "only valid for a navigate action")


def _validate_instance(
    instance: Any,
    registry: Registry,
    path: str,
    screen_ids: set[str],
    *,
    allow_relay: bool = False,
) -> None:
    if not isinstance(instance, dict):
        _fail(path, "expected an object")
    _check_keys(instance, INSTANCE_KEYS, path)

    name = _string(instance.get("component"), f"{path}.component")
    component = registry.component(name)
    if component is None:
        _fail(f"{path}.component", f"unknown component {name!r}")
    if not component.placeable:
        _fail(f"{path}.component", f"{name!r} is not placeable")

    declared_pinned = instance.get("pinned")
    if declared_pinned is not None:
        if not isinstance(declared_pinned, bool):
            _fail(f"{path}.pinned", "expected a boolean")
        if declared_pinned != component.pinned:
            _fail(
                f"{path}.pinned",
                f"{name!r} is {'pinned' if component.pinned else 'not pinned'} "
                "in the registry",
            )

    if not component.pinned:
        x = _int(instance.get("x"), f"{path}.x")
        y = _int(instance.get("y"), f"{path}.y")
        width = _int(instance.get("w"), f"{path}.w")
        height = _int(instance.get("h"), f"{path}.h")
        if not 0 <= x < const.PANEL_WIDTH:
            _fail(f"{path}.x", f"outside 0..{const.PANEL_WIDTH - 1}")
        if not 0 <= y < const.PANEL_HEIGHT:
            _fail(f"{path}.y", f"outside 0..{const.PANEL_HEIGHT - 1}")
        if width <= 0 or x + width > const.PANEL_WIDTH:
            _fail(f"{path}.w", "does not fit on the screen")
        if height <= 0 or y + height > const.PANEL_HEIGHT:
            _fail(f"{path}.h", "does not fit on the screen")
        _check_size_pair(
            name,
            (width, height),
            component.min_size,
            component.max_size,
            f"{path}.size",
        )

    _validate_card_fields(
        instance,
        component.name,
        path,
        screen_ids,
        allow_relay=allow_relay,
    )

    bindings = instance.get("bindings", {})
    if not isinstance(bindings, dict):
        _fail(f"{path}.bindings", "expected an object")
    for slot_name, subject_name in bindings.items():
        if not isinstance(slot_name, str):
            _fail(f"{path}.bindings", "slot names must be strings")
        if not isinstance(subject_name, str):
            _fail(f"{path}.bindings.{slot_name}", "subject name must be a string")
        slot = component.binding(slot_name)
        if slot is None:
            _fail(f"{path}.bindings.{slot_name}", "slot is not declared")
        subject = registry.subject(subject_name)
        if subject is None:
            _fail(
                f"{path}.bindings.{slot_name}",
                f"unknown subject {subject_name!r}",
            )
        if subject.type != slot.type:
            _fail(
                f"{path}.bindings.{slot_name}",
                f"subject type {subject.type!r} does not match slot type {slot.type!r}",
            )


def _validate_screen(
    screen: Any,
    registry: Registry,
    path: str,
    screen_ids: set[str],
    *,
    allow_relay: bool = False,
) -> None:
    if not isinstance(screen, dict):
        _fail(path, "expected an object")
    _check_keys(screen, SCREEN_KEYS, path)

    screen_id = _string(screen.get("id"), f"{path}.id")
    if len(screen_id) > MAX_SCREEN_ID:
        _fail(f"{path}.id", f"longer than {MAX_SCREEN_ID} characters")

    if "chrome" in screen:
        _validate_screen_chrome(screen["chrome"], f"{path}.chrome")

    instances = screen.get("instances")
    if not isinstance(instances, list):
        _fail(f"{path}.instances", "expected a list")
    if len(instances) > const.MAX_LAYOUT_INSTANCES:
        _fail(
            f"{path}.instances",
            f"more than {const.MAX_LAYOUT_INSTANCES} instances",
        )
    for index, instance in enumerate(instances):
        _validate_instance(
            instance,
            registry,
            f"{path}.instances[{index}]",
            screen_ids,
            allow_relay=allow_relay,
        )


def _collect_screen_ids(screens: list[Any]) -> tuple[set[str], list[str]]:
    """Validate screen ids and return the id set plus discovery order."""
    seen_ids: set[str] = set()
    screen_order: list[str] = []
    for index, screen in enumerate(screens):
        path = f"screens[{index}]"
        if not isinstance(screen, dict):
            _fail(path, "expected an object")
        _check_keys(screen, SCREEN_KEYS, path)
        screen_id = _string(screen.get("id"), f"{path}.id")
        if len(screen_id) > MAX_SCREEN_ID:
            _fail(f"{path}.id", f"longer than {MAX_SCREEN_ID} characters")
        if screen_id in seen_ids:
            _fail(f"{path}.id", f"duplicate screen id {screen_id!r}")
        seen_ids.add(screen_id)
        screen_order.append(screen_id)
    return seen_ids, screen_order


def _validate_screen_bodies(
    screens: list[Any],
    registry: Registry,
    seen_ids: set[str],
    *,
    allow_relay: bool = False,
) -> None:
    """Validate every screen's chrome, instances, cards, and bindings."""
    seen_cards: set[str] = set()
    for index, screen in enumerate(screens):
        path = f"screens[{index}]"
        _validate_screen(
            screen,
            registry,
            path,
            seen_ids,
            allow_relay=allow_relay,
        )
        for position, instance in enumerate(screen["instances"]):
            card_id = instance.get("id")
            if card_id is None:
                continue
            if card_id in seen_cards:
                _fail(
                    f"{path}.instances[{position}].id",
                    f"duplicate card id {card_id!r}",
                )
            seen_cards.add(card_id)


def validate_screens(
    screens: Any,
    registry: Registry,
    *,
    allow_relay: bool = False,
) -> None:
    """Validate a screen list without document-level caps.

    The shared library may hold more screens than one panel document: each
    display applies the document caps to its own reachable subset. Card ids
    and navigation targets are still checked across the whole list.
    """
    if not isinstance(screens, list):
        _fail("screens", "expected a list")
    seen_ids, _ = _collect_screen_ids(screens)
    _validate_screen_bodies(
        screens,
        registry,
        seen_ids,
        allow_relay=allow_relay,
    )


def validate_document(
    document: Any,
    registry: Registry,
    device_id: str,
    *,
    allow_relay: bool = False,
) -> None:
    """Raise :class:`LayoutError` unless ``document`` is valid for ``device_id``."""
    if not isinstance(document, dict):
        _fail("document", "expected an object")
    _check_keys(document, TOP_LEVEL_KEYS, "document")

    if document.get("schema_version") != const.LAYOUT_SCHEMA_VERSION:
        _fail(
            "schema_version",
            f"expected {const.LAYOUT_SCHEMA_VERSION}, "
            f"got {document.get('schema_version')!r}",
        )

    revision = _int(document.get("revision"), "revision")
    if revision < 1:
        _fail("revision", "must be at least 1")

    if document.get("device") != device_id:
        _fail("device", "does not match this panel")

    screens = document.get("screens")
    if not isinstance(screens, list) or not screens:
        _fail("screens", "expected a non-empty list")
    if len(screens) > const.MAX_LAYOUT_SCREENS:
        _fail("screens", f"more than {const.MAX_LAYOUT_SCREENS} screens")

    if len(encode_document(document)) > const.MAX_LAYOUT_BYTES:
        _fail("document", f"larger than {const.MAX_LAYOUT_BYTES} bytes")

    seen_ids, screen_order = _collect_screen_ids(screens)

    if "chrome" in document:
        _validate_chrome(document["chrome"], "chrome", seen_ids)

    if "display" in document:
        display = document["display"]
        if not isinstance(display, dict):
            _fail("display", "expected an object")
        for key in ("order", "home"):
            if key not in display:
                _fail(f"display.{key}", "required when display is present")
        validate_display(display, screen_order)

    _validate_screen_bodies(
        screens,
        registry,
        seen_ids,
        allow_relay=allow_relay,
    )


def encode_document(document: dict[str, Any]) -> bytes:
    """The compact UTF-8 encoding whose bytes carry the checksum."""
    text = json.dumps(document, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")


def checksum(document: dict[str, Any]) -> str:
    """SHA-256 of the document bytes as they are sent."""
    return hashlib.sha256(encode_document(document)).hexdigest()


def encode_bootstrap(document: dict[str, Any]) -> str:
    """The bootstrap envelope with the layout spliced in byte for byte.

    The checksum covers exactly the bytes between ``"layout":`` and the
    closing brace, which is what the panel hashes off the wire.
    """
    layout_text = encode_document(document).decode("utf-8")
    return "".join(
        (
            '{"type":',
            json.dumps(const.TYPE_BOOTSTRAP),
            ',"checksum":"',
            hashlib.sha256(layout_text.encode("utf-8")).hexdigest(),
            '","layout":',
            layout_text,
            "}",
        )
    )


def encode_reset() -> str:
    """A bootstrap with no layout: the panel returns to its built-in UI."""
    return "".join(('{"type":', json.dumps(const.TYPE_BOOTSTRAP), ',"layout":null}'))


class LayoutStore:
    """Per-config-entry storage for the current layout document."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    def _store(self, entry_id: str) -> Store[dict[str, Any]]:
        return Store(
            self._hass,
            const.LAYOUT_STORAGE_VERSION,
            f"{const.DOMAIN}.layout.{entry_id}",
        )

    async def async_load(self, entry_id: str) -> dict[str, Any] | None:
        """The stored document, or ``None`` when HA has no layout.

        A reset marker (``{"layout": null}``) also returns ``None``; see
        :meth:`async_is_reset` to distinguish it from "never saved".
        """
        data = await self._store(entry_id).async_load()
        if not isinstance(data, dict):
            return None
        if "layout" in data:
            document = data["layout"]
            return document if isinstance(document, dict) else None
        # Legacy/unwrapped form: the stored object is the document itself.
        return data

    async def async_is_reset(self, entry_id: str) -> bool:
        """Whether the stored state is an explicit reset (not "never saved")."""
        data = await self._store(entry_id).async_load()
        return isinstance(data, dict) and "layout" in data and data["layout"] is None

    async def async_last_revision(self, entry_id: str) -> int:
        """The last stored revision (0 when there is none)."""
        data = await self._store(entry_id).async_load()
        if not isinstance(data, dict):
            return 0
        revision = data.get("revision")
        if isinstance(revision, int) and not isinstance(revision, bool):
            return revision
        return 0

    async def async_save(self, entry_id: str, document: dict[str, Any]) -> None:
        """Store the document for the next bootstrap and reconnect."""
        await self._store(entry_id).async_save(
            {"layout": document, "revision": document.get("revision", 0)}
        )

    async def async_mark_reset(self, entry_id: str) -> None:
        """Remember an explicit reset so it reaches a panel that is offline."""
        revision = await self.async_last_revision(entry_id)
        await self._store(entry_id).async_save({"layout": None, "revision": revision})

    async def async_remove(self, entry_id: str) -> None:
        """Forget the document (used on entry removal)."""
        await self._store(entry_id).async_remove()
