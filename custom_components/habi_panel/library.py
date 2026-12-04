"""The shared screen library shared by every paired panel.

The integration stores one library document (screens plus a display
assignment per config entry) and compiles a panel-specific layout
document from it on save. The library is the editor's source of truth;
panels only ever receive the assembled document.

Storage shape (``Store(hass, 1, "habi_panel.library")``)::

    {"library": {"schema_version": 1, "revision": 12,
                 "screens": [...], "displays": {...}}}

The screen and card rules are not duplicated here: :func:`validate_library`
builds a synthetic panel document containing every screen and validates it
with :func:`layout.validate_document`.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import const, layout
from .registry import Registry

_LOGGER = logging.getLogger(__name__)

TOP_LEVEL_KEYS = frozenset({"schema_version", "revision", "screens", "displays"})
DISPLAY_KEYS = frozenset({"order", "home", "return_after", "header"})
LIBRARY_SCHEMA_VERSION = const.LAYOUT_SCHEMA_VERSION
_DEVICE_SENTINEL = "library"


def _fail(path: str, message: str) -> None:
    raise layout.LayoutError(f"{path}: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int(value: Any, path: str) -> int:
    if not _is_int(value):
        _fail(path, "expected an integer")
    return value


def _check_keys(mapping: dict[str, Any], allowed: frozenset[str], path: str) -> None:
    unknown = set(mapping) - allowed
    if unknown:
        _fail(path, f"unknown keys {sorted(unknown)}")


def empty_library() -> dict[str, Any]:
    """A library with no screens or display assignments."""
    return {
        "schema_version": LIBRARY_SCHEMA_VERSION,
        "revision": 0,
        "screens": [],
        "displays": {},
    }


def default_header() -> dict[str, Any]:
    """The minimal header used when a migrated document has none.

    Omitted header fields fall back to the panel's compiled defaults
    (visible header, room-name title, all widgets shown).
    """
    return {"enabled": True}


def normalize_display(display: Mapping[str, Any]) -> dict[str, Any]:
    """Return a stored display with a complete header object."""
    clean = copy.deepcopy(dict(display))
    if not isinstance(clean.get("header"), dict):
        clean["header"] = default_header()
    return clean


def _clean_screen(screen: Mapping[str, Any]) -> dict[str, Any]:
    """Copy a screen for the library, dropping legacy footer and pinned chrome.

    The footer/navigation dock was removed from the panel: old documents
    may carry ``chrome.footer`` and pinned ``context_header``/
    ``navigation_dock`` instances. The assembled document always carries
    document-level chrome, so the pinned copies are redundant.
    """
    clean = copy.deepcopy(dict(screen))
    chrome = clean.get("chrome")
    if isinstance(chrome, dict):
        chrome.pop("footer", None)
        if not chrome:
            clean.pop("chrome")
    instances = clean.get("instances")
    if isinstance(instances, list):
        clean["instances"] = [
            instance
            for instance in instances
            if not (
                isinstance(instance, dict)
                and instance.get("component") in {"context_header", "navigation_dock"}
            )
        ]
    return clean


def _repair_migrated_screens(screens: list[dict[str, Any]]) -> None:
    """Make a merged screen set self-consistent after dropping screens.

    Merging can strand a card's ``navigate`` target on a screen that was
    dropped by the cap, and two source documents can reuse a card id. Repair
    both before the library is validated or persisted.
    """
    screen_ids = {
        screen["id"]
        for screen in screens
        if isinstance(screen, dict) and isinstance(screen.get("id"), str)
    }
    seen_card_ids: set[str] = set()
    counter = 1
    for screen in screens:
        instances = screen.get("instances")
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if not isinstance(instance, dict):
                continue
            if instance.get("action") == "navigate":
                target = instance.get("action_target")
                if not isinstance(target, str) or target not in screen_ids:
                    instance.pop("action", None)
                    instance.pop("action_target", None)
            card_id = instance.get("id")
            if card_id is None:
                continue
            if not isinstance(card_id, str) or not card_id or card_id in seen_card_ids:
                while True:
                    candidate = f"card_migrated_{counter:04d}"
                    counter += 1
                    if candidate not in seen_card_ids:
                        break
                instance["id"] = candidate
                card_id = candidate
            seen_card_ids.add(card_id)


def _screen_order(library: Mapping[str, Any]) -> list[str]:
    screens = library.get("screens")
    if not isinstance(screens, list):
        return []
    return [
        screen["id"]
        for screen in screens
        if isinstance(screen, dict) and isinstance(screen.get("id"), str)
    ]


def validate_library(library: Any, registry: Registry) -> None:
    """Raise :class:`layout.LayoutError` unless the library is valid."""
    if not isinstance(library, dict):
        _fail("library", "expected an object")
    _check_keys(library, TOP_LEVEL_KEYS, "library")

    if library.get("schema_version") != LIBRARY_SCHEMA_VERSION:
        expected = LIBRARY_SCHEMA_VERSION
        _fail(
            "library.schema_version",
            f"expected {expected}, got {library.get('schema_version')!r}",
        )

    if "revision" in library:
        revision = _int(library["revision"], "library.revision")
        if revision < 0:
            _fail("library.revision", "must be at least 0")

    screens = library.get("screens")
    if not isinstance(screens, list):
        _fail("library.screens", "expected a list")
    if len(screens) > const.MAX_LIBRARY_SCREENS:
        _fail(
            "library.screens",
            f"more than {const.MAX_LIBRARY_SCREENS} screens",
        )

    # Reuse the panel document rules (screens, instances, cards, bindings,
    # navigate targets across the whole library) without duplicating them.
    if screens:
        synthetic = {
            "schema_version": const.LAYOUT_SCHEMA_VERSION,
            "revision": 1,
            "device": _DEVICE_SENTINEL,
            "screens": screens,
        }
        layout.validate_document(synthetic, registry, _DEVICE_SENTINEL)

    screen_order = _screen_order(library)

    displays = library.get("displays")
    if not isinstance(displays, dict):
        _fail("library.displays", "expected an object")
    for entry_id, display in displays.items():
        path = f"library.displays.{entry_id}"
        if not isinstance(entry_id, str) or not entry_id:
            _fail(path, "display keys must be non-empty entry ids")
        if not isinstance(display, dict):
            _fail(path, "expected an object")
        _check_keys(display, DISPLAY_KEYS, path)
        missing = [
            key for key in ("order", "home", "return_after") if key not in display
        ]
        if missing:
            _fail(path, f"missing keys {missing}")
        layout.validate_display(
            {
                "order": display["order"],
                "home": display["home"],
                "return_after": display["return_after"],
            },
            screen_order,
            path,
        )
        if "header" in display:
            layout.validate_header(display["header"], f"{path}.header")


def assemble_document(
    library: Mapping[str, Any],
    entry_id: str,
    device_id: str,
    revision: int,
) -> dict[str, Any]:
    """Build the panel document for one display assignment.

    Every library screen is included; ``display.order`` selects the
    carousel. Footer chrome is never emitted.
    """
    screens = library.get("screens")
    if not isinstance(screens, list):
        _fail("library.screens", "expected a list")
    displays = library.get("displays")
    if not isinstance(displays, dict):
        _fail("library.displays", "expected an object")

    display = displays.get(entry_id)
    if not isinstance(display, dict):
        _fail(f"library.displays.{entry_id}", "no display for this panel")

    resolved = layout.resolve_display(
        {
            key: display[key]
            for key in ("order", "home", "return_after")
            if key in display
        },
        _screen_order(library),
        f"library.displays.{entry_id}",
    )

    header = display.get("header")
    return {
        "schema_version": const.LAYOUT_SCHEMA_VERSION,
        "revision": revision,
        "device": device_id,
        "chrome": {
            "header": copy.deepcopy(header)
            if isinstance(header, dict)
            else default_header()
        },
        "display": resolved,
        "screens": [_clean_screen(screen) for screen in screens],
    }


def _doc_screen_ids(document: Mapping[str, Any]) -> list[str]:
    screens = document.get("screens")
    if not isinstance(screens, list):
        return []
    return [
        screen["id"]
        for screen in screens
        if isinstance(screen, dict) and isinstance(screen.get("id"), str)
    ]


def _doc_display(document: Mapping[str, Any]) -> dict[str, Any]:
    display = document.get("display")
    return display if isinstance(display, dict) else {}


def _legacy_header_screens(document: Mapping[str, Any]) -> set[str] | None:
    """Which screens carried a pinned header in a pre-``chrome`` document.

    ``None`` means the document already has ``chrome`` (no legacy translation
    needed). An empty set means a legacy document with no header at all.
    """
    if "chrome" in document:
        return None
    with_header: set[str] = set()
    screens = document.get("screens")
    if isinstance(screens, list):
        for screen in screens:
            if not isinstance(screen, dict):
                continue
            screen_id = screen.get("id")
            instances = screen.get("instances")
            if not isinstance(screen_id, str) or not isinstance(instances, list):
                continue
            if any(
                isinstance(instance, dict)
                and instance.get("component") == "context_header"
                for instance in instances
            ):
                with_header.add(screen_id)
    return with_header


def _doc_header(document: Mapping[str, Any]) -> dict[str, Any]:
    chrome = document.get("chrome")
    if isinstance(chrome, dict):
        header = chrome.get("header")
        if isinstance(header, dict):
            return copy.deepcopy(header)
    # A truly legacy document with no pinned header had no header at all.
    if _legacy_header_screens(document) == set():
        return {"enabled": False}
    return default_header()


def _doc_order(document: Mapping[str, Any], seen: set[str]) -> list[str]:
    """The old carousel: footer tab targets first, then screen order."""
    order: list[str] = []
    chrome = document.get("chrome")
    if isinstance(chrome, dict):
        footer = chrome.get("footer")
        if isinstance(footer, dict):
            tabs = footer.get("tabs")
            if isinstance(tabs, list):
                for tab in tabs:
                    target = tab.get("target") if isinstance(tab, dict) else None
                    if (
                        isinstance(target, str)
                        and target in seen
                        and target not in order
                    ):
                        order.append(target)
    for screen_id in _doc_screen_ids(document):
        if screen_id in seen and screen_id not in order:
            order.append(screen_id)
    return order


def _entry_key(entry: Any) -> str:
    """Accept a config entry (or its id) as a migration key."""
    value = getattr(entry, "entry_id", entry)
    return value if isinstance(value, str) else str(value)


def migrate_from_panel_documents(
    documents: Mapping[str, dict[str, Any] | None]
    | Iterable[tuple[str, dict[str, Any] | None]],
    registry: Registry | None = None,
) -> dict[str, Any]:
    """Build a library from the stored per-panel documents.

    Screens are merged by id (the first document wins) and capped at the
    panel document limit. Each panel that had a document gets a display
    whose order is its surviving screen ids (falling back to the whole
    library). The result is not persisted; the caller saves it. When a
    registry is supplied the merged library is validated before returning.
    """
    if isinstance(documents, Mapping):
        items = list(documents.items())
    else:
        items = list(documents)

    screens: list[dict[str, Any]] = []
    seen: set[str] = set()
    truncated = False

    for _entry_id, document in items:
        if not isinstance(document, dict):
            continue
        legacy_headers = _legacy_header_screens(document)
        for screen in document.get("screens") or []:
            if not isinstance(screen, dict):
                continue
            screen_id = screen.get("id")
            if not isinstance(screen_id, str) or not screen_id or screen_id in seen:
                continue
            if len(screens) >= const.MAX_LIBRARY_SCREENS:
                truncated = True
                continue
            clean = _clean_screen(screen)
            if legacy_headers is not None and screen_id not in legacy_headers:
                # Pre-``chrome`` documents removed the header by omitting the
                # pinned instance on that screen; carry that into the library.
                chrome = clean.get("chrome")
                if not isinstance(chrome, dict):
                    chrome = {}
                    clean["chrome"] = chrome
                chrome["header"] = False
            screens.append(clean)
            seen.add(screen_id)

    if truncated:
        _LOGGER.warning(
            "Migrated library exceeds %s screens; extra screens were dropped",
            const.MAX_LIBRARY_SCREENS,
        )

    _repair_migrated_screens(screens)
    library_ids = [screen["id"] for screen in screens]
    displays: dict[str, Any] = {}
    for key, document in items:
        entry_id = _entry_key(key)
        if not isinstance(document, dict):
            continue
        order = _doc_order(document, seen)
        if not order:
            order = list(library_ids)
        if not order:
            continue

        stored = _doc_display(document)
        home = stored.get("home")
        if not isinstance(home, str) or home not in order:
            home = "home" if "home" in order else order[0]

        return_after = stored.get("return_after")
        if not _is_int(return_after) or not 0 <= return_after <= const.MAX_RETURN_AFTER:
            return_after = const.DEFAULT_RETURN_AFTER

        displays[entry_id] = {
            "order": order,
            "home": home,
            "return_after": return_after,
            "header": _doc_header(document),
        }

    migrated = {
        "schema_version": LIBRARY_SCHEMA_VERSION,
        "revision": 1 if screens else 0,
        "screens": screens,
        "displays": displays,
    }
    if registry is not None:
        try:
            validate_library(migrated, registry)
        except layout.LayoutError as err:
            _LOGGER.error("Migrated library is invalid and was not used: %s", err)
            return empty_library()
    return migrated


class LibraryStore:
    """Storage for the shared library document."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    def _store(self) -> Store[dict[str, Any]]:
        return Store(
            self._hass,
            const.LIBRARY_STORAGE_VERSION,
            f"{const.DOMAIN}.library",
        )

    async def async_load(self) -> dict[str, Any] | None:
        """The stored library, or ``None`` when there is none."""
        data = await self._store().async_load()
        if not isinstance(data, dict):
            return None
        if "library" in data:
            document = data["library"]
            return document if isinstance(document, dict) else None
        # Legacy/unwrapped form: the stored object is the document itself.
        return data

    async def async_save(self, library: dict[str, Any]) -> None:
        """Persist the library for the next read."""
        await self._store().async_save({"library": library})

    async def async_remove(self) -> None:
        """Forget the library (used by a full reset)."""
        await self._store().async_remove()
