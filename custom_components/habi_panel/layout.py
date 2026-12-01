"""The layout document: validation, encoding, and storage.

Canonical format: ``docs/ha-integration.md`` -> "The layout document".
The panel is the authority on apply; this module enforces the same rules
on save so a bad document never leaves Home Assistant.

The checksum is defined over the exact UTF-8 bytes of the ``layout``
value as sent. :func:`encode_bootstrap` splices the pre-encoded document
into the envelope, so neither side needs a canonical JSON encoder.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import cards, const
from .registry import Registry

TOP_LEVEL_KEYS = frozenset(
    {"schema_version", "revision", "device", "chrome", "screens"}
)
SCREEN_KEYS = frozenset({"id", "instances", "chrome"})
CHROME_KEYS = frozenset({"header", "footer"})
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


def _validate_chrome(chrome: Any, path: str, screen_ids: set[str]) -> None:
    """The panel-wide header and footer configuration."""
    if not isinstance(chrome, dict):
        _fail(path, "expected an object")
    _check_keys(chrome, CHROME_KEYS, path)

    header = chrome.get("header")
    if header is not None:
        if not isinstance(header, dict):
            _fail(f"{path}.header", "expected an object")
        _check_keys(header, CHROME_HEADER_KEYS, f"{path}.header")
        if "enabled" in header:
            _boolean(header["enabled"], f"{path}.header.enabled")
        if "title" in header:
            _card_text(header["title"], f"{path}.header.title")
        widgets = header.get("widgets")
        if widgets is not None:
            if not isinstance(widgets, dict):
                _fail(f"{path}.header.widgets", "expected an object")
            _check_keys(widgets, CHROME_HEADER_WIDGETS, f"{path}.header.widgets")
            for name, visible in widgets.items():
                _boolean(visible, f"{path}.header.widgets.{name}")
        for key, domain in (
            ("weather_entity", "weather"),
            ("indoor_entity", "sensor"),
            ("outdoor_entity", "sensor"),
        ):
            value = header.get(key)
            if value is None:
                continue
            entity = _string(value, f"{path}.header.{key}")
            if len(entity) > const.MAX_ENTITY_ID:
                _fail(
                    f"{path}.header.{key}",
                    f"longer than {const.MAX_ENTITY_ID} characters",
                )
            if not cards.ENTITY_ID.match(entity):
                _fail(
                    f"{path}.header.{key}",
                    "expected a Home Assistant entity id",
                )
            if entity.split(".", 1)[0] != domain:
                _fail(f"{path}.header.{key}", f"expected a {domain} entity")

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
        if entity is None:
            _fail(f"{path}.action", f"{action!r} requires an entity")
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
        if popup not in cards.POPUP_TYPES:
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

    _validate_card_fields(instance, component.name, path, screen_ids)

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
        )


def validate_document(document: Any, registry: Registry, device_id: str) -> None:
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

    seen_ids: set[str] = set()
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

    if "chrome" in document:
        _validate_chrome(document["chrome"], "chrome", seen_ids)

    seen_cards: set[str] = set()
    for index, screen in enumerate(screens):
        path = f"screens[{index}]"
        _validate_screen(screen, registry, path, seen_ids)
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
