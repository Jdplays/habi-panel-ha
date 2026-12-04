"""The shared screen library (schema v3).

The integration stores one library document: content screens, logical
displays, and a panel assignment per display. The library is the editor's
source of truth; panels only ever receive an assembled document containing
the display's reachable screens.

Storage shape (``Store(hass, 1, "habi_panel.library")``)::

    {"library": {"schema_version": 3, "revision": 12,
                 "screens": [...], "displays": {...}}}

Screens are **global** (reusable by every display), **local** (owned by one
logical display), or **archived** (a local screen retained after its display
was deleted). A display is a stable, URL-safe id with an ordered carousel,
home screen, timeout, header, and an optional ``panel_entry_id``.

Screens may also carry library-only ``modes`` (named rect overrides for a
screen's cards) and ``rules`` (triggers that select a mode). Home Assistant
evaluates the rules and pushes a presentation to the panel; neither key is
part of the panel-facing document.

The panel-facing document is unchanged: :func:`assemble_document` selects
the display's reachable set, resolves library-only built-in relays, and
validates the result with :func:`layout.validate_document`.
"""

from __future__ import annotations

import copy
import logging
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import cards, const, layout
from .registry import Registry

_LOGGER = logging.getLogger(__name__)

TOP_LEVEL_KEYS = frozenset({"schema_version", "revision", "screens", "displays"})
SCREEN_KEYS = frozenset(
    {
        "id",
        "scope",
        "owner_display_id",
        "archived",
        "archived_from",
        "instances",
        "chrome",
        "modes",
        "rules",
    }
)
DISPLAY_KEYS = frozenset(
    {
        "id",
        "name",
        "panel_entry_id",
        "order",
        "home",
        "return_after",
        "header",
    }
)
LIBRARY_SCHEMA_VERSION = const.LIBRARY_SCHEMA_VERSION
LIBRARY_ONLY_SCREEN_KEYS = frozenset(
    {
        "scope",
        "owner_display_id",
        "archived",
        "archived_from",
        "modes",
        "rules",
    }
)
SCOPES = frozenset({const.SCREEN_SCOPE_GLOBAL, const.SCREEN_SCOPE_LOCAL})
_DEVICE_SENTINEL = "library"
_SLUG_STRIP = re.compile(r"[^a-z0-9]+")
DISPLAY_ID = re.compile(r"^[a-z0-9_]+$")
DYNAMIC_ID = re.compile(r"^[a-z][a-z0-9_]*$")
TIME_OF_DAY = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_SCREEN_ID = layout.MAX_SCREEN_ID

MODE_KEYS = frozenset({"transition_ms", "cards"})
MODE_CARD_KEYS = frozenset({"x", "y", "w", "h", "visible"})
RULE_KEYS = frozenset(
    {
        "id",
        "mode",
        "when",
        "priority",
        "hold",
        "navigate",
        "dismissible",
        "displays",
    }
)
TRIGGER_KEYS = {
    "state": frozenset({"type", "entity", "to", "from", "for"}),
    "numeric": frozenset({"type", "entity", "above", "below", "for"}),
    "time": frozenset({"type", "at", "days"}),
    "event": frozenset({"type", "event"}),
    "manual": frozenset({"type"}),
}
RESERVED_MODE_IDS = frozenset({"default"})


def _fail(path: str, message: str) -> None:
    raise layout.LayoutError(f"{path}: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int(value: Any, path: str) -> int:
    if not _is_int(value):
        _fail(path, "expected an integer")
    return value


def _number(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "expected a number")
    try:
        number = float(value)
    except OverflowError, ValueError:
        _fail(path, "expected a finite number")
    if not math.isfinite(number):
        _fail(path, "expected a finite number")
    return number


def _boolean(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        _fail(path, "expected a boolean")
    return value


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(path, "expected a non-empty string")
    return value


def _check_keys(mapping: dict[str, Any], allowed: frozenset[str], path: str) -> None:
    unknown = set(mapping) - allowed
    if unknown:
        _fail(path, f"unknown keys {sorted(unknown)}")


def slugify(
    value: str,
    *,
    default: str = "display",
    limit: int = const.MAX_DISPLAY_ID,
) -> str:
    """A lowercase, URL-safe id fragment (truncated to ``limit``)."""
    slug = _SLUG_STRIP.sub("_", str(value).lower()).strip("_")
    if not slug:
        slug = default
    slug = slug[:limit].strip("_")
    return slug or default[:limit]


def _unique_id(base: str, taken: set[str], limit: int) -> str:
    """Return ``base`` or a numeric-suffixed variant not in ``taken``."""
    candidate = base[:limit].strip("_") or "item"
    if candidate not in taken:
        return candidate
    counter = 2
    while True:
        suffix = f"_{counter}"
        room = max(1, limit - len(suffix))
        stem = base[:room].strip("_") or "item"
        candidate = f"{stem[:room]}{suffix}"
        if candidate not in taken:
            return candidate
        counter += 1


def empty_library() -> dict[str, Any]:
    """A library with no screens or displays."""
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


def normalize_display(
    display: Mapping[str, Any],
    display_id: str | None = None,
) -> dict[str, Any]:
    """Return a stored display with a complete header object and id."""
    clean = copy.deepcopy(dict(display))
    if display_id is not None:
        clean["id"] = display_id
    if not isinstance(clean.get("header"), dict):
        clean["header"] = default_header()
    return clean


def _screen_archived(screen: Mapping[str, Any]) -> bool:
    return screen.get("archived") is True


def _screen_taken_ids(library: Mapping[str, Any]) -> set[str]:
    screens = library.get("screens")
    if not isinstance(screens, list):
        return set()
    return {
        screen["id"]
        for screen in screens
        if isinstance(screen, dict) and isinstance(screen.get("id"), str)
    }


def _screen_map(library: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    screens = library.get("screens")
    if not isinstance(screens, list):
        return {}
    return {
        screen["id"]: screen
        for screen in screens
        if isinstance(screen, dict) and isinstance(screen.get("id"), str)
    }


def _navigate_targets(screen: Mapping[str, Any]) -> list[str]:
    instances = screen.get("instances")
    if not isinstance(instances, list):
        return []
    targets: list[str] = []
    for instance in instances:
        if (
            isinstance(instance, dict)
            and instance.get("action") == "navigate"
            and isinstance(instance.get("action_target"), str)
        ):
            targets.append(instance["action_target"])
    return targets


def _screen_uses_relay(screen: Mapping[str, Any]) -> bool:
    instances = screen.get("instances")
    if not isinstance(instances, list):
        return False
    return any(
        isinstance(instance, dict) and instance.get("relay") is not None
        for instance in instances
    )


def _screen_reachable_by(screen: Mapping[str, Any], display_id: str) -> bool:
    if screen.get("scope") == const.SCREEN_SCOPE_GLOBAL:
        return True
    return screen.get("owner_display_id") == display_id


def _reachable_screen_ids(
    screen_map: Mapping[str, dict[str, Any]],
    display: Mapping[str, Any],
    display_id: str,
) -> list[str]:
    """Carousel order plus the transitive closure of ``navigate`` targets."""
    order = display.get("order")
    if not isinstance(order, list):
        return []

    reachable: list[str] = []
    seen: set[str] = set()
    for screen_id in order:
        if not isinstance(screen_id, str) or screen_id in seen:
            continue
        screen = screen_map.get(screen_id)
        if (
            screen is None
            or _screen_archived(screen)
            or not _screen_reachable_by(screen, display_id)
        ):
            continue
        reachable.append(screen_id)
        seen.add(screen_id)

    queue = list(reachable)
    while queue:
        screen = screen_map.get(queue.pop(0))
        if screen is None:
            continue
        for target in _navigate_targets(screen):
            if target in seen:
                continue
            target_screen = screen_map.get(target)
            if target_screen is None or _screen_archived(target_screen):
                continue
            if not _screen_reachable_by(target_screen, display_id):
                continue
            reachable.append(target)
            seen.add(target)
            queue.append(target)
    return reachable


def display_screens(
    document: Mapping[str, Any],
    display_id: str,
) -> dict[str, dict[str, Any]]:
    """The reachable screen objects for one display, excluding archived ones."""
    displays = document.get("displays")
    if not isinstance(displays, dict):
        return {}
    display = displays.get(display_id)
    if not isinstance(display, dict):
        return {}
    screen_map = _screen_map(document)
    return {
        screen_id: screen_map[screen_id]
        for screen_id in _reachable_screen_ids(screen_map, display, display_id)
        if not _screen_archived(screen_map[screen_id])
    }


def _validate_nav_targets(
    screen: Mapping[str, Any],
    screen_map: Mapping[str, dict[str, Any]],
    scope: str,
    display_id: str | None,
) -> None:
    """Raise unless every navigate target is legal for the screen's scope."""
    for target in _navigate_targets(screen):
        target_screen = screen_map.get(target)
        path = f"library.screens.{screen.get('id')}"
        if target_screen is None:
            _fail(path, f"navigate target {target!r} does not exist")
        if _screen_archived(target_screen):
            _fail(
                path,
                f'screen "{screen.get("id")}" navigates to archived screen "{target}"',
            )
        target_scope = target_screen.get("scope")
        if scope == const.SCREEN_SCOPE_GLOBAL:
            if target_scope != const.SCREEN_SCOPE_GLOBAL:
                _fail(
                    path,
                    f'global screen "{screen.get("id")}" navigates to local '
                    f'screen "{target}"; global screens may only navigate to '
                    "global screens",
                )
            continue
        if target_scope == const.SCREEN_SCOPE_LOCAL and (
            not display_id or target_screen.get("owner_display_id") != display_id
        ):
            _fail(
                path,
                f'local screen "{screen.get("id")}" navigates to local screen '
                f'"{target}" owned by another display',
            )


def _dynamic_id(value: Any, path: str, limit: int) -> str:
    value = _string(value, path)
    if len(value) > limit:
        _fail(path, f"longer than {limit} characters")
    if not DYNAMIC_ID.match(value):
        _fail(path, "use lowercase letters, digits or '_', starting with a letter")
    return value


def _entity_id(value: Any, path: str) -> str:
    entity = _string(value, path)
    if len(entity) > const.MAX_ENTITY_ID:
        _fail(path, f"longer than {const.MAX_ENTITY_ID} characters")
    if not cards.ENTITY_ID.match(entity):
        _fail(path, "expected a Home Assistant entity id")
    return entity


def _mode_card_map(screen: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    instances = screen.get("instances")
    if not isinstance(instances, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for instance in instances:
        if not isinstance(instance, dict):
            continue
        card_id = instance.get("id")
        if isinstance(card_id, str) and card_id:
            result[card_id] = instance
    return result


def _validate_mode_card(
    card_map: Mapping[str, dict[str, Any]],
    card_id: Any,
    override: Any,
    registry: Registry,
    path: str,
) -> None:
    """One mode card override: merged with the card's base rect."""
    card_id = _string(card_id, path)
    if not isinstance(override, dict):
        _fail(path, "expected an object")
    _check_keys(override, MODE_CARD_KEYS, path)
    if not override:
        _fail(path, "expected at least one override")

    base = card_map.get(card_id)
    if base is None:
        _fail(path, f"unknown card {card_id!r} on this screen")
    if base.get("pinned") is True:
        _fail(path, "a mode cannot target a pinned card")

    component_name = base.get("component")
    component = (
        registry.component(component_name) if isinstance(component_name, str) else None
    )
    if component is None or not component.placeable:
        _fail(path, f"{component_name!r} is not a placeable card")

    x = _int(override.get("x", base.get("x")), f"{path}.x")
    y = _int(override.get("y", base.get("y")), f"{path}.y")
    width = _int(override.get("w", base.get("w")), f"{path}.w")
    height = _int(override.get("h", base.get("h")), f"{path}.h")
    if "visible" in override:
        _boolean(override["visible"], f"{path}.visible")

    if not 0 <= x < const.PANEL_WIDTH:
        _fail(f"{path}.x", f"outside 0..{const.PANEL_WIDTH - 1}")
    if not 0 <= y < const.PANEL_HEIGHT:
        _fail(f"{path}.y", f"outside 0..{const.PANEL_HEIGHT - 1}")
    if width <= 0 or x + width > const.PANEL_WIDTH:
        _fail(f"{path}.w", "does not fit on the screen")
    if height <= 0 or y + height > const.PANEL_HEIGHT:
        _fail(f"{path}.h", "does not fit on the screen")

    low, high = component.min_size, component.max_size
    if low is None or high is None:
        # A placeable component without a declared range can still be sized
        # anywhere that fits the panel.
        low = (1, 1)
        high = (const.PANEL_WIDTH, const.PANEL_HEIGHT)
    if not (low[0] <= width <= high[0] and low[1] <= height <= high[1]):
        _fail(
            f"{path}.size",
            f"{component_name} size {width}x{height} is outside "
            f"{low[0]}x{low[1]}..{high[0]}x{high[1]}",
        )


def _validate_modes(
    screen: Mapping[str, Any],
    registry: Registry,
    path: str,
) -> None:
    """Optional per-screen modes: named rect/visibility overrides."""
    modes = screen.get("modes")
    if modes is None:
        return
    if not isinstance(modes, dict):
        _fail(f"{path}.modes", "expected an object")
    if not modes:
        _fail(f"{path}.modes", "expected at least one mode")
    if len(modes) > const.MAX_SCREEN_MODES:
        _fail(
            f"{path}.modes",
            f"more than {const.MAX_SCREEN_MODES} modes",
        )

    card_map = _mode_card_map(screen)
    for mode_id, mode in modes.items():
        mode_path = f"{path}.modes.{mode_id}"
        _dynamic_id(mode_id, mode_path, const.MAX_MODE_ID)
        if mode_id in RESERVED_MODE_IDS:
            _fail(mode_path, "reserved mode id")
        if not isinstance(mode, dict):
            _fail(mode_path, "expected an object")
        _check_keys(mode, MODE_KEYS, mode_path)

        transition = mode.get("transition_ms")
        if transition is not None:
            transition = _int(transition, f"{mode_path}.transition_ms")
            if not (
                const.MIN_MODE_TRANSITION_MS
                <= transition
                <= const.MAX_MODE_TRANSITION_MS
            ):
                _fail(
                    f"{mode_path}.transition_ms",
                    f"outside {const.MIN_MODE_TRANSITION_MS}.."
                    f"{const.MAX_MODE_TRANSITION_MS}",
                )

        overrides = mode.get("cards")
        if not isinstance(overrides, dict) or not overrides:
            _fail(f"{mode_path}.cards", "expected a non-empty object")
        for card_id, override in overrides.items():
            _validate_mode_card(
                card_map,
                card_id,
                override,
                registry,
                f"{mode_path}.cards.{card_id}",
            )


def _validate_trigger(
    when: Any,
    path: str,
) -> None:
    """Validate one rule trigger and its per-type fields."""
    if not isinstance(when, dict):
        _fail(path, "expected an object")
    trigger_type = when.get("type")
    if not isinstance(trigger_type, str) or trigger_type not in TRIGGER_KEYS:
        _fail(
            f"{path}.type",
            f"expected one of {sorted(TRIGGER_KEYS)}",
        )
    _check_keys(when, TRIGGER_KEYS[trigger_type], path)

    if trigger_type == "manual":
        return

    if trigger_type == "time":
        at = _string(when.get("at"), f"{path}.at")
        if not TIME_OF_DAY.match(at):
            _fail(f"{path}.at", "expected a 24-hour time such as 07:30")
        days = when.get("days")
        if days is not None:
            if not isinstance(days, list) or not days:
                _fail(f"{path}.days", "expected a non-empty list")
            seen: set[str] = set()
            for index, day in enumerate(days):
                day_path = f"{path}.days[{index}]"
                day = _string(day, day_path)
                if day not in const.WEEKDAYS:
                    _fail(day_path, f"expected one of {list(const.WEEKDAYS)}")
                if day in seen:
                    _fail(day_path, f"duplicate day {day!r}")
                seen.add(day)
        return

    if trigger_type == "event":
        event = _string(when.get("event"), f"{path}.event")
        if len(event) > const.MAX_EVENT_TYPE:
            _fail(
                f"{path}.event",
                f"longer than {const.MAX_EVENT_TYPE} characters",
            )
        return

    _entity_id(when.get("entity"), f"{path}.entity")

    if trigger_type == "state":
        to = when.get("to")
        if isinstance(to, str):
            states = [to]
        elif isinstance(to, list):
            if not to:
                _fail(f"{path}.to", "expected a non-empty list")
            if len(to) > const.MAX_TRIGGER_STATES:
                _fail(
                    f"{path}.to",
                    f"more than {const.MAX_TRIGGER_STATES} states",
                )
            states = []
            for index, state in enumerate(to):
                state_path = f"{path}.to[{index}]"
                states.append(_string(state, state_path))
            if len(set(states)) != len(states):
                _fail(f"{path}.to", "duplicate states")
        else:
            _fail(f"{path}.to", "expected a string or a list of strings")
        if "from" in when:
            _string(when["from"], f"{path}.from")
        if "for" in when:
            wait = _int(when["for"], f"{path}.for")
            if not 0 <= wait <= const.MAX_RULE_FOR:
                _fail(f"{path}.for", f"outside 0..{const.MAX_RULE_FOR}")
        return

    # numeric
    if "for" in when:
        wait = _int(when["for"], f"{path}.for")
        if not 0 <= wait <= const.MAX_RULE_FOR:
            _fail(f"{path}.for", f"outside 0..{const.MAX_RULE_FOR}")
    above = when.get("above")
    below = when.get("below")
    if above is None and below is None:
        _fail(path, "expected at least one of 'above' or 'below'")
    if above is not None:
        above = _number(above, f"{path}.above")
    if below is not None:
        below = _number(below, f"{path}.below")
    if above is not None and below is not None and above >= below:
        _fail(path, "'above' must be less than 'below'")


def _validate_rules(
    screen: Mapping[str, Any],
    path: str,
    display_ids: set[str] | None,
) -> None:
    """Optional per-screen rules: triggers that select a mode."""
    rules = screen.get("rules")
    if rules is None:
        return
    if not isinstance(rules, list):
        _fail(f"{path}.rules", "expected a list")
    if len(rules) > const.MAX_SCREEN_RULES:
        _fail(
            f"{path}.rules",
            f"more than {const.MAX_SCREEN_RULES} rules",
        )

    modes = screen.get("modes")
    mode_ids = set(modes) if isinstance(modes, dict) else set()
    seen: set[str] = set()
    for index, rule in enumerate(rules):
        rule_path = f"{path}.rules[{index}]"
        if not isinstance(rule, dict):
            _fail(rule_path, "expected an object")
        _check_keys(rule, RULE_KEYS, rule_path)

        rule_id = _dynamic_id(rule.get("id"), f"{rule_path}.id", const.MAX_RULE_ID)
        if rule_id in seen:
            _fail(f"{rule_path}.id", f"duplicate rule id {rule_id!r}")
        seen.add(rule_id)

        mode = _string(rule.get("mode"), f"{rule_path}.mode")
        if mode not in mode_ids:
            _fail(f"{rule_path}.mode", f"unknown mode {mode!r} on this screen")

        _validate_trigger(rule.get("when"), f"{rule_path}.when")
        when = rule.get("when")
        if (
            isinstance(when, dict)
            and when.get("type") == "state"
            and "from" in when
            and _int(rule.get("hold", 0), f"{rule_path}.hold") == 0
        ):
            _fail(
                f"{rule_path}.when.from",
                "requires a hold greater than 0 (edge-triggered)",
            )

        if "priority" in rule:
            priority = _int(rule["priority"], f"{rule_path}.priority")
            if not 0 <= priority <= const.MAX_RULE_PRIORITY:
                _fail(
                    f"{rule_path}.priority",
                    f"outside 0..{const.MAX_RULE_PRIORITY}",
                )
        if "hold" in rule:
            hold = _int(rule["hold"], f"{rule_path}.hold")
            if not 0 <= hold <= const.MAX_RULE_HOLD:
                _fail(f"{rule_path}.hold", f"outside 0..{const.MAX_RULE_HOLD}")
        for key in ("navigate", "dismissible"):
            if key in rule:
                _boolean(rule[key], f"{rule_path}.{key}")

        displays = rule.get("displays")
        if displays is not None:
            if not isinstance(displays, list) or not displays:
                _fail(f"{rule_path}.displays", "expected a non-empty list")
            if len(displays) > const.MAX_RULE_DISPLAYS:
                _fail(
                    f"{rule_path}.displays",
                    f"more than {const.MAX_RULE_DISPLAYS} displays",
                )
            seen_displays: set[str] = set()
            for display_index, display_id in enumerate(displays):
                display_path = f"{rule_path}.displays[{display_index}]"
                display_id = _string(display_id, display_path)
                if not DISPLAY_ID.match(display_id):
                    _fail(
                        display_path,
                        "use only lowercase letters, digits or '_'",
                    )
                if display_id in seen_displays:
                    _fail(display_path, f"duplicate display {display_id!r}")
                if display_ids is not None and display_id not in display_ids:
                    _fail(display_path, f"unknown display {display_id!r}")
                seen_displays.add(display_id)


def _prune_display_scope(screens: list[Any], display_id: str) -> None:
    """Drop a deleted display from every rule's optional scope.

    A rule scoped only to that display can never run again, so it is
    removed rather than widened to every display.
    """
    for screen in screens:
        if not isinstance(screen, dict):
            continue
        rules = screen.get("rules")
        if not isinstance(rules, list):
            continue
        kept: list[Any] = []
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            displays = rule.get("displays")
            if not isinstance(displays, list):
                kept.append(rule)
                continue
            narrowed = [value for value in displays if value != display_id]
            if len(narrowed) == len(displays):
                kept.append(rule)
            elif narrowed:
                kept.append({**rule, "displays": narrowed})
        if kept:
            screen["rules"] = kept
        else:
            screen.pop("rules", None)


def _scope_cloned_rules(
    screen: dict[str, Any],
    scope: str,
    display_id: str | None,
) -> None:
    """Drop cloned rules that are scoped away from the clone's display.

    A global clone keeps its scopes. A local clone (tailor or local
    duplicate) only keeps rules that apply to its owner or are unscoped.
    """
    if scope != const.SCREEN_SCOPE_LOCAL or display_id is None:
        return
    rules = screen.get("rules")
    if not isinstance(rules, list):
        return
    kept = [
        rule
        for rule in rules
        if not isinstance(rule, dict)
        or not isinstance(rule.get("displays"), list)
        or display_id in rule["displays"]
    ]
    if kept:
        screen["rules"] = kept
    else:
        screen.pop("rules", None)


def _validate_screens(library: Mapping[str, Any], registry: Registry) -> None:
    screens = library.get("screens")
    if not isinstance(screens, list):
        _fail("library.screens", "expected a list")
    if len(screens) > const.MAX_LIBRARY_SCREENS:
        _fail(
            "library.screens",
            f"more than {const.MAX_LIBRARY_SCREENS} screens",
        )

    stripped: list[dict[str, Any]] = []
    raw_displays = library.get("displays")
    display_ids = set(raw_displays) if isinstance(raw_displays, dict) else None
    for index, screen in enumerate(screens):
        path = f"library.screens[{index}]"
        if not isinstance(screen, dict):
            _fail(path, "expected an object")
        _check_keys(screen, SCREEN_KEYS, path)
        _string(screen.get("id"), f"{path}.id")
        scope = screen.get("scope")
        if not isinstance(scope, str) or scope not in SCOPES:
            _fail(f"{path}.scope", f"expected one of {sorted(SCOPES)}")
        if scope == const.SCREEN_SCOPE_LOCAL:
            _string(screen.get("owner_display_id"), f"{path}.owner_display_id")
        elif "owner_display_id" in screen:
            _fail(f"{path}.owner_display_id", "forbidden on a global screen")
        if "archived" in screen:
            if not isinstance(screen["archived"], bool):
                _fail(f"{path}.archived", "expected a boolean")
            if scope != const.SCREEN_SCOPE_LOCAL:
                _fail(f"{path}.archived", "only valid on a local screen")
        if "archived_from" in screen:
            if not isinstance(screen["archived_from"], str):
                _fail(f"{path}.archived_from", "expected a string")
            if scope != const.SCREEN_SCOPE_LOCAL or not _screen_archived(screen):
                _fail(
                    f"{path}.archived_from",
                    "only valid on an archived local screen",
                )
        stripped.append(
            {
                key: value
                for key, value in screen.items()
                if key not in LIBRARY_ONLY_SCREEN_KEYS
            }
        )

    # Reuse the panel document's screen/instance/card/binding rules without
    # its per-document screen and byte caps (each display has its own cap).
    layout.validate_screens(stripped, registry, allow_relay=True)

    # Modes and rules are checked after the base screens so a bad card is
    # reported at its own path, not under a mode that happens to mention it.
    for index, screen in enumerate(screens):
        path = f"library.screens[{index}]"
        _validate_modes(screen, registry, path)
        _validate_rules(screen, path, display_ids)

    screen_map = _screen_map(library)
    for screen in screens:
        if _screen_archived(screen):
            # Archived screens are read-only and never legal targets.
            continue
        _validate_nav_targets(
            screen,
            screen_map,
            screen["scope"],
            screen.get("owner_display_id"),
        )


def _validate_displays(
    library: Mapping[str, Any],
    screen_map: Mapping[str, dict[str, Any]],
    entry_ids: set[str] | None,
) -> None:
    displays = library.get("displays")
    if not isinstance(displays, dict):
        _fail("library.displays", "expected an object")

    screen_ids = list(screen_map)
    assigned_entries: set[str] = set()
    for display_id, display in displays.items():
        path = f"library.displays.{display_id}"
        if not isinstance(display_id, str) or not display_id:
            _fail(path, "display keys must be non-empty ids")
        if len(display_id) > const.MAX_DISPLAY_ID:
            _fail(path, f"longer than {const.MAX_DISPLAY_ID} characters")
        if not DISPLAY_ID.match(display_id):
            _fail(path, "use only lowercase letters, digits or '_'")
        if not isinstance(display, dict):
            _fail(path, "expected an object")
        _check_keys(display, DISPLAY_KEYS, path)

        if display.get("id") != display_id:
            _fail(f"{path}.id", "must match the display key")
        name = _string(display.get("name"), f"{path}.name")
        if len(name) > const.MAX_DISPLAY_NAME:
            _fail(
                f"{path}.name",
                f"longer than {const.MAX_DISPLAY_NAME} characters",
            )

        panel_entry_id = display.get("panel_entry_id")
        if panel_entry_id is not None:
            if not isinstance(panel_entry_id, str) or not panel_entry_id:
                _fail(
                    f"{path}.panel_entry_id",
                    "expected a non-empty string or null",
                )
            if entry_ids is not None and panel_entry_id not in entry_ids:
                _fail(
                    f"{path}.panel_entry_id",
                    f"unknown config entry {panel_entry_id!r}",
                )
            if panel_entry_id in assigned_entries:
                _fail(
                    f"{path}.panel_entry_id",
                    f"config entry {panel_entry_id!r} is already assigned",
                )
            assigned_entries.add(panel_entry_id)

        missing = [
            key for key in ("order", "home", "return_after") if key not in display
        ]
        if missing:
            _fail(path, f"missing keys {missing}")
        for key in ("order", "home", "return_after"):
            if display[key] is None:
                _fail(f"{path}.{key}", "expected a value, not null")

        layout.validate_display(
            {
                "order": display["order"],
                "home": display["home"],
                "return_after": display["return_after"],
            },
            screen_ids,
            path,
        )
        if "header" in display:
            layout.validate_header(display["header"], f"{path}.header")

        for index, screen_id in enumerate(display["order"]):
            screen = screen_map[screen_id]
            if _screen_archived(screen):
                _fail(
                    f"{path}.order[{index}]",
                    f"archived screen {screen_id!r} is not allowed",
                )
            if screen["scope"] == const.SCREEN_SCOPE_LOCAL and (
                screen.get("owner_display_id") != display_id
            ):
                _fail(
                    f"{path}.order[{index}]",
                    f"local screen {screen_id!r} is owned by another display",
                )

        reachable = _reachable_screen_ids(screen_map, display, display_id)
        if len(reachable) > const.MAX_LAYOUT_SCREENS:
            _fail(
                path,
                f'Display "{name}" uses {len(reachable)} screens including '
                f"linked screens; the panel limit is "
                f"{const.MAX_LAYOUT_SCREENS}.",
            )
        if panel_entry_id is None and any(
            _screen_uses_relay(screen_map[screen_id]) for screen_id in reachable
        ):
            _fail(
                path,
                f'Display "{name}" uses a built-in relay but has no panel assigned.',
            )


def _validate_local_owners(library: Mapping[str, Any]) -> None:
    """Reject live local screens whose owner display no longer exists.

    Archived screens keep their owner id as provenance after a display is
    deleted, so they are exempt.
    """
    displays = library.get("displays")
    if not isinstance(displays, dict):
        return
    screens = library.get("screens")
    if not isinstance(screens, list):
        return
    for index, screen in enumerate(screens):
        if not isinstance(screen, dict):
            continue
        if screen.get("scope") != const.SCREEN_SCOPE_LOCAL:
            continue
        if _screen_archived(screen):
            continue
        owner = screen.get("owner_display_id")
        if owner not in displays:
            _fail(
                f"library.screens[{index}].owner_display_id",
                f"unknown display {owner!r}",
            )


def validate_library(
    library: Any,
    registry: Registry,
    entry_ids: set[str] | None = None,
) -> None:
    """Raise :class:`layout.LayoutError` unless the library is valid."""
    if not isinstance(library, dict):
        _fail("library", "expected an object")
    _check_keys(library, TOP_LEVEL_KEYS, "library")

    if library.get("schema_version") != LIBRARY_SCHEMA_VERSION:
        _fail(
            "library.schema_version",
            f"expected {LIBRARY_SCHEMA_VERSION}, got {library.get('schema_version')!r}",
        )

    if "revision" in library:
        revision = _int(library["revision"], "library.revision")
        if revision < 0:
            _fail("library.revision", "must be at least 0")

    _validate_screens(library, registry)
    _validate_displays(library, _screen_map(library), entry_ids)
    _validate_local_owners(library)


def _relay_entity(relay_entities: Any, relay: Any) -> str | None:
    if (
        not _is_int(relay)
        or relay < 1
        or relay_entities is None
        or isinstance(relay_entities, (str, bytes))
    ):
        return None
    try:
        entity = relay_entities[relay - 1]
    except IndexError, KeyError, TypeError:
        return None
    return entity if isinstance(entity, str) and entity else None


def _assemble_screen(
    screen: Mapping[str, Any],
    display_name: str,
    relay_entities: Sequence[str | None] | None,
) -> dict[str, Any]:
    clean = _clean_screen(screen)
    for key in LIBRARY_ONLY_SCREEN_KEYS:
        clean.pop(key, None)

    instances = clean.get("instances")
    if not isinstance(instances, list):
        return clean
    for instance in instances:
        if not isinstance(instance, dict):
            continue
        if "relay" not in instance:
            continue
        relay = instance["relay"]
        if relay is None:
            # ``relay`` is library-only even when its value is null.
            del instance["relay"]
            continue
        entity = _relay_entity(relay_entities, relay)
        if entity is None:
            raise layout.LayoutError(
                f'Display "{display_name}" uses built-in relay {relay} but '
                f"its panel has no relay {relay} entity"
            )
        instance["entity"] = entity
        del instance["relay"]
    return clean


def assemble_document(
    library: Mapping[str, Any],
    display_id: str,
    device_id: str,
    revision: int,
    relay_entities: Sequence[str | None] | None = None,
) -> dict[str, Any]:
    """Build the panel document for one logical display.

    Only the display's reachable set (carousel plus linked screens) is
    emitted. Library-only screen keys are stripped and a built-in relay is
    resolved to the assigned panel's switch entity.
    """
    screens = library.get("screens")
    if not isinstance(screens, list):
        _fail("library.screens", "expected a list")
    displays = library.get("displays")
    if not isinstance(displays, dict):
        _fail("library.displays", "expected an object")

    display = displays.get(display_id)
    if not isinstance(display, dict):
        _fail(f"library.displays.{display_id}", "no display for this panel")

    screen_map = _screen_map(library)
    resolved = layout.resolve_display(
        {
            key: display[key]
            for key in ("order", "home", "return_after")
            if key in display
        },
        list(screen_map),
        f"library.displays.{display_id}",
    )

    display_name = display.get("name")
    if not isinstance(display_name, str) or not display_name:
        display_name = display_id
    reachable = _reachable_screen_ids(screen_map, display, display_id)
    if not reachable:
        _fail(
            f"library.displays.{display_id}",
            "has no reachable screens for this panel",
        )
    reachable_ids = set(reachable)
    resolved["order"] = [
        screen_id for screen_id in resolved["order"] if screen_id in reachable_ids
    ]
    if not resolved["order"]:
        _fail(
            f"library.displays.{display_id}",
            "has no reachable carousel screens for this panel",
        )
    if resolved["home"] not in resolved["order"]:
        resolved["home"] = (
            "home" if "home" in resolved["order"] else resolved["order"][0]
        )

    document_screens = [
        _assemble_screen(screen_map[screen_id], display_name, relay_entities)
        for screen_id in reachable
    ]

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
        "screens": document_screens,
    }


def _clean_screen(screen: Mapping[str, Any]) -> dict[str, Any]:
    """Copy a screen, dropping removed footer and pinned chrome.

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


def _entry_key(entry: Any) -> str:
    """Accept a config entry (or its id) as a migration key."""
    value = getattr(entry, "entry_id", entry)
    return value if isinstance(value, str) else str(value)


def _entry_name(entry_names: Mapping[str, str] | None, entry_id: str) -> str:
    if entry_names is not None:
        name = entry_names.get(entry_id)
        if isinstance(name, str) and name:
            return name[: const.MAX_DISPLAY_NAME]
    return entry_id[: const.MAX_DISPLAY_NAME]


def migrate_v2_library(document: Mapping[str, Any]) -> dict[str, Any]:
    """Upgrade a stored v2 library to schema v3.

    The v2 shape is already valid as v3 because ``modes`` and ``rules`` are
    optional on every screen; only the schema marker changes. The copy keeps
    any forward-compatible keys so a later migration can use them.
    """
    migrated = copy.deepcopy(dict(document))
    migrated["schema_version"] = LIBRARY_SCHEMA_VERSION
    return migrated


def migrate_v1_library(
    library: Mapping[str, Any],
    entry_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Upgrade a stored v1 library to the current schema (v3).

    Every existing screen becomes global (they were shared by every panel).
    Every entry-keyed display becomes a logical display with a slugged id,
    ``panel_entry_id`` set to the old key, and the old composition.
    """
    raw_screens = library.get("screens")
    screens: list[dict[str, Any]] = []
    if isinstance(raw_screens, list):
        for screen in raw_screens:
            if not isinstance(screen, dict):
                continue
            clean = copy.deepcopy(screen)
            for key in LIBRARY_ONLY_SCREEN_KEYS:
                clean.pop(key, None)
            clean["scope"] = const.SCREEN_SCOPE_GLOBAL
            screens.append(clean)
    _repair_migrated_screens(screens)
    screen_ids = [
        screen["id"] for screen in screens if isinstance(screen.get("id"), str)
    ]

    displays: dict[str, Any] = {}
    taken_ids: set[str] = set()
    raw_displays = library.get("displays")
    if isinstance(raw_displays, dict):
        for key, display in raw_displays.items():
            if not isinstance(key, str) or not key or not isinstance(display, dict):
                continue
            name = _entry_name(entry_names, key)
            display_id = _unique_id(
                slugify(name),
                taken_ids,
                const.MAX_DISPLAY_ID,
            )
            taken_ids.add(display_id)

            order: list[str] = []
            raw_order = display.get("order")
            if isinstance(raw_order, list):
                for screen_id in raw_order:
                    if (
                        isinstance(screen_id, str)
                        and screen_id in screen_ids
                        and screen_id not in order
                    ):
                        order.append(screen_id)
            if not order:
                order = list(screen_ids)
            if not order:
                continue

            home = display.get("home")
            if not isinstance(home, str) or home not in order:
                home = "home" if "home" in order else order[0]
            return_after = display.get("return_after")
            if (
                not _is_int(return_after)
                or not 0 <= return_after <= const.MAX_RETURN_AFTER
            ):
                return_after = const.DEFAULT_RETURN_AFTER
            header = display.get("header")
            displays[display_id] = {
                "id": display_id,
                "name": name,
                "panel_entry_id": key,
                "order": order,
                "home": home,
                "return_after": return_after,
                "header": (
                    copy.deepcopy(header)
                    if isinstance(header, dict)
                    else default_header()
                ),
            }

    revision = library.get("revision")
    if not _is_int(revision) or revision < 0:
        revision = 0
    return {
        "schema_version": LIBRARY_SCHEMA_VERSION,
        "revision": revision,
        "screens": screens,
        "displays": displays,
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
    """The document's carousel order.

    A document with a ``display`` already recorded its carousel; use it
    verbatim so design-only screens stay out of the carousel. Legacy
    documents without one fall back to the footer tab targets (the old
    carousel) followed by document screen order.
    """
    order: list[str] = []
    stored = _doc_display(document)
    raw_order = stored.get("order")
    if isinstance(raw_order, list):
        for screen_id in raw_order:
            if (
                isinstance(screen_id, str)
                and screen_id in seen
                and screen_id not in order
            ):
                order.append(screen_id)
        if order:
            return order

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


def migrate_from_panel_documents(
    documents: Mapping[str, dict[str, Any] | None]
    | Iterable[tuple[str, dict[str, Any] | None]],
    registry: Registry | None = None,
    entry_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build a v2 library from the stored per-panel documents.

    Screens are merged by id (the first document wins) and capped at the
    library limit. Every screen becomes global. Each panel that had a
    document gets a logical display with a slugged id, its ``entry_id`` as
    ``panel_entry_id``, and the old carousel/header. The result is not
    persisted; the caller saves it. When a registry is supplied the merged
    library is validated before returning.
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
            for key in LIBRARY_ONLY_SCREEN_KEYS:
                clean.pop(key, None)
            if legacy_headers is not None and screen_id not in legacy_headers:
                # Pre-``chrome`` documents removed the header by omitting the
                # pinned instance on that screen; carry that into the library.
                chrome = clean.get("chrome")
                if not isinstance(chrome, dict):
                    chrome = {}
                    clean["chrome"] = chrome
                chrome["header"] = False
            clean["scope"] = const.SCREEN_SCOPE_GLOBAL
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
    taken_ids: set[str] = set()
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

        name = _entry_name(entry_names, entry_id)
        display_id = _unique_id(
            slugify(name),
            taken_ids,
            const.MAX_DISPLAY_ID,
        )
        taken_ids.add(display_id)
        displays[display_id] = {
            "id": display_id,
            "name": name,
            "panel_entry_id": entry_id,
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


def _copy_library(library: Mapping[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(dict(library))


def _find_screen(
    library: Mapping[str, Any],
    screen_id: str,
) -> dict[str, Any]:
    screen = _screen_map(library).get(screen_id)
    if screen is None:
        _fail(f"library.screens.{screen_id}", f"unknown screen {screen_id!r}")
    return screen


def _taken_card_ids(library: Mapping[str, Any]) -> set[str]:
    taken: set[str] = set()
    screens = library.get("screens")
    if not isinstance(screens, list):
        return taken
    for screen in screens:
        if not isinstance(screen, dict):
            continue
        instances = screen.get("instances")
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if isinstance(instance, dict) and isinstance(instance.get("id"), str):
                taken.add(instance["id"])
    return taken


def _regenerate_card_ids(
    screen: dict[str, Any],
    taken: set[str],
) -> dict[str, str]:
    """Give every card a fresh id; return the old->new mapping."""
    mapping: dict[str, str] = {}
    instances = screen.get("instances")
    if not isinstance(instances, list):
        return mapping
    for instance in instances:
        if not isinstance(instance, dict):
            continue
        card_id = instance.get("id")
        if not isinstance(card_id, str) or not card_id:
            continue
        new_id = _unique_id(
            f"{card_id}_copy",
            taken,
            const.MAX_CARD_ID,
        )
        instance["id"] = new_id
        mapping[card_id] = new_id
        taken.add(new_id)
    return mapping


def _remap_mode_cards(
    screen: dict[str, Any],
    mapping: Mapping[str, str],
) -> None:
    """Point a cloned screen's mode overrides at its fresh card ids."""
    modes = screen.get("modes")
    if not isinstance(modes, dict):
        return
    for mode in modes.values():
        if not isinstance(mode, dict):
            continue
        overrides = mode.get("cards")
        if not isinstance(overrides, dict):
            continue
        mode["cards"] = {
            mapping.get(card_id, card_id): rect for card_id, rect in overrides.items()
        }


def tailor_screen(
    library: Mapping[str, Any],
    display_id: str,
    screen_id: str,
) -> tuple[dict[str, Any], str]:
    """Create a local copy of a global screen for one display.

    The copy replaces the global screen in that display's carousel/home and
    in-display navigate targets are remapped to the copy. Other displays and
    global screens are untouched.
    """
    updated = _copy_library(library)
    displays = updated.get("displays")
    if not isinstance(displays, dict) or not isinstance(displays.get(display_id), dict):
        _fail(f"library.displays.{display_id}", f"unknown display {display_id!r}")
    display = displays[display_id]

    source = _find_screen(updated, screen_id)
    if source.get("scope") != const.SCREEN_SCOPE_GLOBAL or _screen_archived(source):
        _fail(
            f"library.screens.{screen_id}",
            "only a global screen can be tailored",
        )
    order = display.get("order")
    if not isinstance(order, list) or screen_id not in order:
        _fail(
            f"library.displays.{display_id}.order",
            f"screen {screen_id!r} is not in the display carousel",
        )

    taken = _screen_taken_ids(updated)
    new_id = _unique_id(
        slugify(f"{display_id}_{screen_id}", limit=MAX_SCREEN_ID),
        taken,
        MAX_SCREEN_ID,
    )
    taken.add(new_id)

    clone = copy.deepcopy(source)
    clone["id"] = new_id
    clone["scope"] = const.SCREEN_SCOPE_LOCAL
    clone["owner_display_id"] = display_id
    clone.pop("archived", None)
    clone.pop("archived_from", None)
    card_ids = _regenerate_card_ids(clone, _taken_card_ids(updated))
    _remap_mode_cards(clone, card_ids)
    _scope_cloned_rules(clone, const.SCREEN_SCOPE_LOCAL, display_id)
    updated["screens"].append(clone)

    order = display.get("order")
    if isinstance(order, list):
        display["order"] = [
            new_id if candidate == screen_id else candidate for candidate in order
        ]
    if display.get("home") == screen_id:
        display["home"] = new_id

    for screen in updated["screens"]:
        if (
            screen.get("scope") != const.SCREEN_SCOPE_LOCAL
            or screen.get("owner_display_id") != display_id
        ):
            continue
        instances = screen.get("instances")
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if (
                isinstance(instance, dict)
                and instance.get("action") == "navigate"
                and instance.get("action_target") == screen_id
            ):
                instance["action_target"] = new_id
    return updated, new_id


def archive_display_screens(
    library: Mapping[str, Any],
    display_id: str,
) -> dict[str, Any]:
    """Archive a deleted display's local screens, then remove the display."""
    updated = _copy_library(library)
    displays = updated.get("displays")
    if not isinstance(displays, dict) or not isinstance(displays.get(display_id), dict):
        # Idempotent: a display that is already gone is left alone.
        return updated
    display = displays[display_id]
    name = display.get("name")
    if not isinstance(name, str) or not name:
        name = display_id

    screens = updated.get("screens")
    if isinstance(screens, list):
        for screen in screens:
            if (
                isinstance(screen, dict)
                and screen.get("scope") == const.SCREEN_SCOPE_LOCAL
                and screen.get("owner_display_id") == display_id
            ):
                screen["archived"] = True
                screen["archived_from"] = name
        _prune_display_scope(screens, display_id)
    displays.pop(display_id, None)
    return updated


def promote_screen(
    library: Mapping[str, Any],
    screen_id: str,
) -> dict[str, Any]:
    """Make a local or archived screen global after checking its targets."""
    updated = _copy_library(library)
    screen = _find_screen(updated, screen_id)
    if screen.get("scope") == const.SCREEN_SCOPE_GLOBAL:
        _fail(f"library.screens.{screen_id}", "screen is already global")
    _validate_nav_targets(
        screen,
        _screen_map(updated),
        const.SCREEN_SCOPE_GLOBAL,
        None,
    )
    screen["scope"] = const.SCREEN_SCOPE_GLOBAL
    screen.pop("owner_display_id", None)
    screen.pop("archived", None)
    screen.pop("archived_from", None)
    return updated


def restore_screen(
    library: Mapping[str, Any],
    screen_id: str,
    display_id: str,
) -> dict[str, Any]:
    """Restore an archived screen as local to ``display_id``."""
    updated = _copy_library(library)
    screen = _find_screen(updated, screen_id)
    if not _screen_archived(screen):
        _fail(f"library.screens.{screen_id}", "only an archived screen can be restored")
    displays = updated.get("displays")
    if not isinstance(displays, dict) or not isinstance(displays.get(display_id), dict):
        _fail(f"library.displays.{display_id}", f"unknown display {display_id!r}")

    _validate_nav_targets(
        screen,
        _screen_map(updated),
        const.SCREEN_SCOPE_LOCAL,
        display_id,
    )
    screen["scope"] = const.SCREEN_SCOPE_LOCAL
    screen["owner_display_id"] = display_id
    screen.pop("archived", None)
    screen.pop("archived_from", None)
    return updated


def duplicate_screen(
    library: Mapping[str, Any],
    screen_id: str,
    scope: str = const.SCREEN_SCOPE_GLOBAL,
    display_id: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Clone a screen as a new global or display-local screen."""
    if not isinstance(scope, str) or scope not in SCOPES:
        _fail("scope", f"expected one of {sorted(SCOPES)}")
    if scope == const.SCREEN_SCOPE_LOCAL:
        displays = library.get("displays")
        if (
            not isinstance(display_id, str)
            or not isinstance(displays, dict)
            or not isinstance(displays.get(display_id), dict)
        ):
            _fail("display_id", "a local duplicate needs a known display")
    else:
        display_id = None

    updated = _copy_library(library)
    source = _find_screen(updated, screen_id)
    taken = _screen_taken_ids(updated)
    new_id = _unique_id(
        slugify(f"{screen_id}_copy", limit=MAX_SCREEN_ID),
        taken,
        MAX_SCREEN_ID,
    )

    clone = copy.deepcopy(source)
    clone["id"] = new_id
    clone["scope"] = scope
    if display_id is not None:
        clone["owner_display_id"] = display_id
    else:
        clone.pop("owner_display_id", None)
    clone.pop("archived", None)
    clone.pop("archived_from", None)
    card_ids = _regenerate_card_ids(clone, _taken_card_ids(updated))
    _remap_mode_cards(clone, card_ids)
    _scope_cloned_rules(clone, scope, display_id)
    _validate_nav_targets(clone, _screen_map(updated), scope, display_id)
    updated["screens"].append(clone)
    return updated, new_id


def delete_screen(
    library: Mapping[str, Any],
    screen_id: str,
) -> dict[str, Any]:
    """Remove a screen and repair every display and navigate reference."""
    updated = _copy_library(library)
    screens = updated.get("screens")
    if not isinstance(screens, list):
        _fail("library.screens", "expected a list")
    for index, screen in enumerate(screens):
        if isinstance(screen, dict) and screen.get("id") == screen_id:
            del screens[index]
            break
    else:
        _fail(f"library.screens.{screen_id}", f"unknown screen {screen_id!r}")

    for screen in screens:
        if not isinstance(screen, dict):
            continue
        instances = screen.get("instances")
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if (
                isinstance(instance, dict)
                and instance.get("action") == "navigate"
                and instance.get("action_target") == screen_id
            ):
                instance.pop("action", None)
                instance.pop("action_target", None)

    displays = updated.get("displays")
    empty_displays: list[str] = []
    if isinstance(displays, dict):
        for display_id, display in displays.items():
            if not isinstance(display, dict):
                continue
            order = display.get("order")
            if not isinstance(order, list):
                continue
            new_order = [candidate for candidate in order if candidate != screen_id]
            if len(new_order) == len(order):
                continue
            if not new_order:
                empty_displays.append(display_id)
                continue
            display["order"] = new_order
            if display.get("home") == screen_id:
                display["home"] = "home" if "home" in new_order else new_order[0]

    for display_id in empty_displays:
        updated = archive_display_screens(updated, display_id)
    return updated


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
