"""Home Assistant-side runtime for dynamic screen modes.

The shared library stores library-only ``modes`` and ``rules`` on a screen.
Home Assistant evaluates those rules and pushes a presentation message over
the panel session; the layout document itself never carries them.

The controller is deliberately independent of :mod:`session`: it receives the
reachable screens for one display and a ``send`` callback, and owns every
timer/listener it creates. All state changes happen on the event loop.
"""

from __future__ import annotations

import functools
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_time,
    async_track_state_change_event,
)
from homeassistant.util import dt as dt_util

from . import const

_Trigger = str
_TEST_RULE_ID = "__test__"


@dataclass
class _RuleState:
    """One evaluated rule (library rule or the synthetic test rule)."""

    rule: dict[str, Any]
    screen_id: str
    mode: str
    trigger: _Trigger
    priority: int
    hold: int
    navigate: bool
    dismissible: bool
    active: bool = False
    suppressed: bool = False
    sequence: int = 0
    condition: bool | None = None
    for_timer: Callable[[], None] | None = None
    active_timer: Callable[[], None] | None = None
    hold_deadline: float | None = None
    time_unsub: Callable[[], None] | None = None
    event_unsub: Callable[[], None] | None = None

    @property
    def when(self) -> dict[str, Any]:
        when = self.rule.get("when")
        return when if isinstance(when, dict) else {}

    @property
    def level(self) -> bool:
        """Whether this rule stays active while its condition holds."""
        return self.trigger in {"state", "numeric"} and self.hold == 0


@dataclass
class _ScreenRuntime:
    """The runtime state for one reachable screen."""

    screen_id: str
    screen: Mapping[str, Any]
    instances: dict[str, Mapping[str, Any]]
    modes: dict[str, Mapping[str, Any]]
    rules: list[_RuleState]
    test_rule: _RuleState | None = None


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    return default


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return number if math.isfinite(number) else None


def _remaining_hold(rule: _RuleState, now: float) -> int:
    """Seconds left on a held activation (0 when unheld or expired)."""
    if rule.hold <= 0:
        return 0
    if rule.hold_deadline is None:
        return rule.hold
    return max(0, math.ceil(rule.hold_deadline - now))


class DynamicsController:
    """Evaluate one display's screen rules and push presentations."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        screens: Mapping[str, Mapping[str, Any]],
        library_revision: int,
        send: Callable[[dict[str, Any]], None],
        *,
        display_id: str | None = None,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self._screens_source = screens
        self._revision = (
            library_revision
            if isinstance(library_revision, int)
            and not isinstance(library_revision, bool)
            else 0
        )
        self._send = send
        self._display_id = display_id
        self._screens: dict[str, _ScreenRuntime] = {}
        self._entity_rules: dict[str, list[_RuleState]] = {}
        self._last_modes: dict[str, str] = {}
        self._state_unsub: Callable[[], None] | None = None
        self._sequence = 0
        self._started = False

    # -- lifecycle ------------------------------------------------------

    def start(self, snapshot: Mapping[str, Any] | None = None) -> None:
        """Build the runtime, subscribe to triggers, and emit the initial state.

        ``snapshot`` may carry suppression and transient activations from a
        previous controller for the same display; it is applied before the
        initial evaluation so a dismissed rule does not pop back after a save.
        """
        if self._started:
            return
        self._started = True
        self._screens = self._build_screens()
        self._apply_snapshot_state(snapshot)

        entities: set[str] = set()
        for runtime in self._screens.values():
            for rule in runtime.rules:
                if rule.trigger in {"state", "numeric"}:
                    entity = rule.when.get("entity")
                    if isinstance(entity, str):
                        entities.add(entity)
                        self._entity_rules.setdefault(entity, []).append(rule)
                elif rule.trigger == "event":
                    event_type = rule.when.get("event")
                    if isinstance(event_type, str):
                        rule.event_unsub = self.hass.bus.async_listen(
                            event_type,
                            functools.partial(self._handle_event, rule),
                        )
                elif rule.trigger == "time":
                    self._schedule_time(rule)

        if entities:
            self._state_unsub = async_track_state_change_event(
                self.hass,
                sorted(entities),
                self._handle_state_change,
            )

        # Evaluate what is already true; the initial emission carries no
        # navigate because the panel is already showing this screen. Held
        # edge rules present in a snapshot are skipped: their prior condition
        # (and remaining hold) is restored below, so a save cannot turn into
        # a fresh false->true edge.
        skip_edges = self._snapshot_edge_keys(snapshot)
        for runtime in self._screens.values():
            for rule in runtime.rules:
                if rule.trigger not in {"state", "numeric"}:
                    continue
                if (runtime.screen_id, rule.rule.get("id")) in skip_edges:
                    continue
                self._evaluate_condition(rule, None, allow_from=False)
        self._restore_transients(snapshot)
        self._emit(navigate_allowed=False)

    @staticmethod
    def _snapshot_edge_keys(
        snapshot: Mapping[str, Any] | None,
    ) -> set[tuple[Any, Any]]:
        if not isinstance(snapshot, Mapping):
            return set()
        items = snapshot.get("transient")
        if not isinstance(items, list):
            return set()
        return {
            (item.get("screen"), item.get("rule"))
            for item in items
            if isinstance(item, dict) and item.get("kind") == "edge"
        }

    def stop(self) -> None:
        """Cancel every timer/listener and forget all runtime state."""
        self._started = False
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        for runtime in self._screens.values():
            for rule in runtime.rules:
                self._cancel_for(rule)
                self._cancel_active(rule)
                if rule.time_unsub is not None:
                    rule.time_unsub()
                    rule.time_unsub = None
                if rule.event_unsub is not None:
                    rule.event_unsub()
                    rule.event_unsub = None
                rule.active = False
        self._screens = {}
        self._entity_rules = {}
        self._last_modes = {}

    # -- public queries and actions ------------------------------------

    def resend(self, revision: int | None = None) -> bool:
        """Re-emit the current active modes after a reconnect or reboot.

        The panel starts from its base layout, so the diff baseline is reset
        to default. No navigation is implied by restoring the snapshot.
        """
        if revision is not None and isinstance(revision, int):
            self._revision = revision
        self._last_modes = {}
        return self._emit(navigate_allowed=False)

    def active_modes(self) -> dict[str, str]:
        """The current non-default mode winner per screen."""
        result: dict[str, str] = {}
        for screen_id, runtime in self._screens.items():
            winner = self._winner(runtime)
            if winner is not None and winner.mode != "default":
                result[screen_id] = winner.mode
        return result

    def snapshot(self) -> dict[str, Any]:
        """State that must survive a controller rebuild.

        Level rules re-evaluate from HA state, but a dismissed level rule
        stays suppressed, and a time/event/test activation is not derivable
        from current entity values. Hold deadlines are converted to seconds
        remaining.
        """
        suppressed: set[tuple[str, str]] = set()
        transient: list[dict[str, Any]] = []
        now = time.monotonic()
        for screen_id, runtime in self._screens.items():
            test_rule = runtime.test_rule
            if test_rule is not None and test_rule.active:
                transient.append(
                    {
                        "screen": screen_id,
                        "mode": test_rule.mode,
                        "test": True,
                        "remaining": _remaining_hold(test_rule, now),
                    }
                )
            for rule in runtime.rules:
                if rule is test_rule:
                    continue
                rule_id = rule.rule.get("id")
                if rule.suppressed and isinstance(rule_id, str):
                    suppressed.add((screen_id, rule_id))
                if rule.active and rule.trigger in {"time", "event"}:
                    transient.append(
                        {
                            "screen": screen_id,
                            "rule": rule_id,
                            "mode": rule.mode,
                            "remaining": _remaining_hold(rule, now),
                        }
                    )
                if (
                    rule.trigger in {"state", "numeric"}
                    and rule.hold > 0
                    and rule.condition is not None
                ):
                    transient.append(
                        {
                            "screen": screen_id,
                            "rule": rule_id,
                            "mode": rule.mode,
                            "kind": "edge",
                            "active": rule.active,
                            "remaining": _remaining_hold(rule, now),
                            "condition": rule.condition,
                        }
                    )
        return {"suppressed": suppressed, "transient": transient}

    def _apply_snapshot_state(self, snapshot: Mapping[str, Any] | None) -> None:
        """Restore dismiss suppression before the initial evaluation."""
        if not isinstance(snapshot, Mapping):
            return
        suppressed = snapshot.get("suppressed")
        if not isinstance(suppressed, (set, list, tuple)):
            return
        for item in suppressed:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            screen_id, rule_id = item
            runtime = self._screens.get(screen_id)
            if runtime is None:
                continue
            for rule in runtime.rules:
                if rule.rule.get("id") == rule_id and rule.level:
                    # Suppression only ever clears on a level rule's
                    # false transition; never carry it onto an edge/time rule.
                    rule.suppressed = True

    def _restore_transients(self, snapshot: Mapping[str, Any] | None) -> None:
        """Re-activate time/event/test modes that a rebuild would lose."""
        if not isinstance(snapshot, Mapping):
            return
        items = snapshot.get("transient")
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            screen_id = item.get("screen")
            mode = item.get("mode")
            runtime = (
                self._screens.get(screen_id) if isinstance(screen_id, str) else None
            )
            if runtime is None or mode not in runtime.modes:
                continue
            remaining = _int(item.get("remaining"))
            if item.get("test") is True:
                self._replace_test_rule(runtime, mode, max(0, remaining), active=True)
                continue
            rule_id = item.get("rule")
            if item.get("kind") == "edge":
                for rule in runtime.rules:
                    if rule.rule.get("id") != rule_id or rule.mode != mode:
                        continue
                    rule.condition = bool(item.get("condition"))
                    if item.get("active") is True:
                        self._restore_active(rule, remaining)
                    break
                continue
            for rule in runtime.rules:
                if rule.rule.get("id") != rule_id or rule.mode != mode:
                    continue
                if rule.hold > 0 and remaining <= 0:
                    break
                self._restore_active(rule, remaining)
                break

    def _replace_test_rule(
        self,
        runtime: _ScreenRuntime,
        mode: str,
        hold: int,
        *,
        active: bool,
    ) -> _RuleState:
        """Install (or replace) the synthetic manual rule for one screen."""
        if runtime.test_rule is not None:
            previous = runtime.test_rule
            self._cancel_for(previous)
            self._cancel_active(previous)
            previous.active = False
            runtime.rules = [rule for rule in runtime.rules if rule is not previous]
            runtime.test_rule = None

        test_rule = _RuleState(
            rule={
                "id": _TEST_RULE_ID,
                "mode": mode,
                "when": {"type": "manual"},
                "priority": const.MAX_RULE_PRIORITY,
                "hold": hold,
                "dismissible": True,
            },
            screen_id=runtime.screen_id,
            mode=mode,
            trigger="manual",
            priority=const.MAX_RULE_PRIORITY,
            hold=hold,
            navigate=True,
            dismissible=True,
        )
        runtime.rules.append(test_rule)
        runtime.test_rule = test_rule
        if active:
            self._restore_active(test_rule, hold)
        return test_rule

    def _restore_active(self, rule: _RuleState, remaining: int) -> None:
        """Mark a rule active and, if held, schedule the remaining time."""
        if rule.active or not self._started:
            return
        if rule.hold > 0 and remaining <= 0:
            return
        rule.active = True
        rule.sequence = self._sequence = self._sequence + 1
        if rule.hold > 0:
            rule.hold_deadline = time.monotonic() + remaining
            rule.active_timer = async_call_later(
                self.hass,
                remaining,
                functools.partial(self._fire_hold, rule),
            )

    def activate_test(self, screen: str, mode: str, hold: int = 0) -> bool:
        """Activate a synthetic manual rule on ``screen`` for ``mode``.

        ``hold=0`` keeps it active until dismissed or superseded. Any prior
        test rule on that screen is replaced. Returns whether a presentation
        was sent.
        """
        runtime = self._screens.get(screen)
        if runtime is None or mode not in runtime.modes:
            return False
        self._replace_test_rule(runtime, mode, max(0, _int(hold)), active=True)
        return self._emit(navigate_allowed=True)

    def dismiss(self, screen: str, mode: str) -> bool:
        """Dismiss active, dismissible rules for one screen/mode.

        A level-triggered state/numeric rule is suppressed until its
        condition goes false; every other rule is simply deactivated.
        Returns whether anything was dismissed.
        """
        runtime = self._screens.get(screen)
        if runtime is None:
            return False
        dismissed = False
        for rule in runtime.rules:
            if not (rule.active and rule.mode == mode and rule.dismissible):
                continue
            dismissed = True
            self._cancel_for(rule)
            if rule.level:
                rule.suppressed = True
            self._deactivate(rule)
        if dismissed:
            self._emit(navigate_allowed=False)
        return dismissed

    # -- screen/rule construction --------------------------------------

    def _build_screens(self) -> dict[str, _ScreenRuntime]:
        result: dict[str, _ScreenRuntime] = {}
        for screen_id, screen in self._screens_source.items():
            if not isinstance(screen_id, str) or not isinstance(screen, Mapping):
                continue
            if screen.get("archived") is True:
                # Archived screens are read-only; never run their rules.
                continue
            instances = self._instance_map(screen)
            modes = {
                mode_id: mode
                for mode_id, mode in self._mode_items(screen)
                if isinstance(mode_id, str) and isinstance(mode, Mapping)
            }
            rules = self._build_rules(screen_id, screen, modes)
            result[screen_id] = _ScreenRuntime(
                screen_id=screen_id,
                screen=screen,
                instances=instances,
                modes=modes,
                rules=rules,
            )
        return result

    @staticmethod
    def _instance_map(screen: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
        instances = screen.get("instances")
        if not isinstance(instances, list):
            return {}
        result: dict[str, Mapping[str, Any]] = {}
        for instance in instances:
            if not isinstance(instance, Mapping):
                continue
            card_id = instance.get("id")
            if isinstance(card_id, str) and card_id:
                result[card_id] = instance
        return result

    @staticmethod
    def _mode_items(screen: Mapping[str, Any]) -> list[tuple[str, Any]]:
        modes = screen.get("modes")
        if not isinstance(modes, dict):
            return []
        return list(modes.items())

    def _build_rules(
        self,
        screen_id: str,
        screen: Mapping[str, Any],
        modes: Mapping[str, Mapping[str, Any]],
    ) -> list[_RuleState]:
        raw_rules = screen.get("rules")
        if not isinstance(raw_rules, list):
            return []
        rules: list[_RuleState] = []
        for raw in raw_rules:
            if not isinstance(raw, dict):
                continue
            when = raw.get("when")
            if not isinstance(when, dict):
                continue
            trigger = when.get("type")
            if not isinstance(trigger, str):
                continue
            mode = raw.get("mode")
            if not isinstance(mode, str) or mode not in modes:
                continue
            displays = raw.get("displays")
            if (
                self._display_id is not None
                and isinstance(displays, list)
                and self._display_id not in displays
            ):
                continue
            rules.append(
                _RuleState(
                    rule=raw,
                    screen_id=screen_id,
                    mode=mode,
                    trigger=trigger,
                    priority=_int(raw.get("priority")),
                    hold=_int(raw.get("hold")),
                    navigate=raw.get("navigate") is True,
                    dismissible=raw.get("dismissible") is True,
                )
            )
        return rules

    # -- trigger handling ----------------------------------------------

    def _evaluate_condition(
        self,
        rule: _RuleState,
        event: Any,
        *,
        allow_from: bool,
    ) -> None:
        """Apply one state/numeric evaluation (initial or state-change)."""
        matches = self._condition(rule)
        previous = rule.condition
        if not matches:
            rule.condition = False
            self._condition_false(rule)
            return

        if rule.level:
            rule.condition = True
            if rule.suppressed or rule.active:
                return
            self._schedule_activation(rule)
            return

        # Edge-triggered state/numeric rule (hold > 0). A state-change event
        # that does not start in the rule's `from` state is not this rule's
        # edge. If the previous evaluation was already true, this is an
        # attribute-only update (or a self-transition): keep the active edge
        # and any pending `for` timer. If it was false, remember "not yet"
        # so a later real from->to transition can still fire.
        if allow_from and not self._from_matches(rule, event):
            rule.condition = previous is True
            return
        rule.condition = True
        if rule.active:
            if previous is False:
                # A new edge while the previous hold is still running
                # restarts the hold (motion keeps the screen awake).
                self._activate(rule)
            return
        if previous is True:
            # Still true from an earlier evaluation; not a new edge.
            return
        self._schedule_activation(rule)

    def _condition(self, rule: _RuleState) -> bool:
        entity = rule.when.get("entity")
        if not isinstance(entity, str):
            return False
        state = self.hass.states.get(entity)
        if state is None:
            return False
        if rule.trigger == "state":
            target = rule.when.get("to")
            if isinstance(target, str):
                return state.state == target
            if isinstance(target, list):
                return state.state in target
            return False
        value = _parse_number(state.state)
        if value is None:
            return False
        above = _parse_number(rule.when.get("above"))
        below = _parse_number(rule.when.get("below"))
        if above is not None and value <= above:
            return False
        if below is not None and value >= below:
            return False
        return True

    def _from_matches(self, rule: _RuleState, event: Any) -> bool:
        if rule.trigger != "state" or "from" not in rule.when:
            return True
        if event is None:
            return False
        old_state = event.data.get("old_state")
        return old_state is not None and old_state.state == rule.when["from"]

    def _condition_false(self, rule: _RuleState) -> None:
        self._cancel_for(rule)
        if rule.level:
            if rule.active:
                self._deactivate(rule)
            rule.suppressed = False
        # An edge-triggered activation survives until its hold expires.

    def _schedule_activation(self, rule: _RuleState) -> None:
        if not self._started or rule.active or rule.for_timer is not None:
            return
        wait = _int(rule.when.get("for"))
        if wait > 0:
            rule.for_timer = async_call_later(
                self.hass,
                wait,
                functools.partial(self._fire_for, rule),
            )
        else:
            self._activate(rule)

    @callback
    def _fire_for(self, rule: _RuleState, _now: Any) -> None:
        rule.for_timer = None
        if not self._started:
            return
        if rule.trigger in {"state", "numeric"}:
            matches = self._condition(rule)
            rule.condition = matches
            if not matches:
                return
        self._activate(rule)
        self._emit(navigate_allowed=True)

    @callback
    def _handle_state_change(self, event: Any) -> None:
        if not self._started:
            return
        entity = event.data.get("entity_id")
        for rule in self._entity_rules.get(entity, ()):
            self._evaluate_condition(rule, event, allow_from=True)
        self._emit(navigate_allowed=True)

    @callback
    def _handle_event(self, rule: _RuleState, _event: Any) -> None:
        if not self._started:
            return
        self._activate(rule)
        self._emit(navigate_allowed=True)

    def _schedule_time(self, rule: _RuleState) -> None:
        at = rule.when.get("at")
        if not isinstance(at, str):
            return
        days = rule.when.get("days")
        allowed = (
            [day for day in days if isinstance(day, str)]
            if isinstance(days, list)
            else None
        )
        point = self._next_time(at, allowed, dt_util.now())
        if point is None:
            return
        rule.time_unsub = async_track_point_in_time(
            self.hass,
            functools.partial(self._fire_time, rule),
            point,
        )

    @staticmethod
    def _next_time(
        at: str,
        days: list[str] | None,
        now: Any,
    ) -> Any | None:
        try:
            hour, minute = (int(part) for part in at.split(":", 1))
        except ValueError:
            return None
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        if days:
            # WEEKDAYS is Monday=0, matching datetime.weekday().
            while const.WEEKDAYS[candidate.weekday()] not in days:
                candidate += timedelta(days=1)
        return candidate

    @callback
    def _fire_time(self, rule: _RuleState, _now: Any) -> None:
        rule.time_unsub = None
        if not self._started:
            return
        self._activate(rule)
        self._schedule_time(rule)
        self._emit(navigate_allowed=True)

    # -- activation bookkeeping ---------------------------------------

    def _activate(self, rule: _RuleState) -> None:
        if not self._started:
            return
        if rule.level and (rule.active or rule.suppressed):
            return
        self._cancel_active(rule)
        rule.active = True
        rule.sequence = self._sequence = self._sequence + 1
        if not rule.level and rule.hold > 0:
            rule.hold_deadline = time.monotonic() + rule.hold
            rule.active_timer = async_call_later(
                self.hass,
                rule.hold,
                functools.partial(self._fire_hold, rule),
            )

    def _deactivate(self, rule: _RuleState) -> None:
        rule.active = False
        self._cancel_active(rule)

    def _cancel_for(self, rule: _RuleState) -> None:
        if rule.for_timer is not None:
            rule.for_timer()
            rule.for_timer = None

    def _cancel_active(self, rule: _RuleState) -> None:
        if rule.active_timer is not None:
            rule.active_timer()
            rule.active_timer = None
        rule.hold_deadline = None

    @callback
    def _fire_hold(self, rule: _RuleState, _now: Any) -> None:
        rule.active_timer = None
        rule.hold_deadline = None
        if not self._started:
            return
        self._deactivate(rule)
        self._emit(navigate_allowed=True)

    # -- presentation ---------------------------------------------------

    def _winner(self, runtime: _ScreenRuntime) -> _RuleState | None:
        winner: _RuleState | None = None
        for rule in runtime.rules:
            if not rule.active or rule.suppressed:
                continue
            if winner is None or (rule.priority, rule.sequence) > (
                winner.priority,
                winner.sequence,
            ):
                winner = rule
        return winner

    def _emit(self, *, navigate_allowed: bool) -> bool:
        if not self._started:
            return False
        current: dict[str, str] = {}
        winners: dict[str, _RuleState | None] = {}
        for screen_id, runtime in self._screens.items():
            winner = self._winner(runtime)
            winners[screen_id] = winner
            current[screen_id] = winner.mode if winner is not None else "default"

        changed = [
            screen_id
            for screen_id in sorted(current)
            if self._last_modes.get(screen_id, "default") != current[screen_id]
        ]
        if not changed:
            return False

        presentations: dict[str, dict[str, Any]] = {}
        navigate: str | None = None
        navigate_sequence = -1
        for screen_id in changed:
            previous = self._last_modes.get(screen_id, "default")
            mode = current[screen_id]
            runtime = self._screens[screen_id]
            if mode == "default":
                presentations[screen_id] = {
                    "mode": "default",
                    "transition_ms": const.DEFAULT_MODE_TRANSITION_MS,
                    "cards": [],
                }
            else:
                presentations[screen_id] = self._presentation(runtime, mode)
                winner = winners[screen_id]
                if (
                    navigate_allowed
                    and previous == "default"
                    and winner is not None
                    and winner.navigate
                    and winner.sequence > navigate_sequence
                ):
                    navigate = screen_id
                    navigate_sequence = winner.sequence
            self._last_modes[screen_id] = mode

        payload: dict[str, Any] = {
            "type": const.TYPE_PRESENTATION,
            "revision": self._revision,
            "presentations": presentations,
        }
        if navigate is not None:
            payload["navigate"] = navigate
        self._send(payload)
        return True

    def _presentation(
        self,
        runtime: _ScreenRuntime,
        mode_id: str,
    ) -> dict[str, Any]:
        mode = runtime.modes.get(mode_id)
        mode = mode if isinstance(mode, Mapping) else {}
        overrides = mode.get("cards")
        overrides = overrides if isinstance(overrides, Mapping) else {}
        transition = _int(
            mode.get("transition_ms"),
            const.DEFAULT_MODE_TRANSITION_MS,
        )

        touched: set[str] = set()
        for candidate in runtime.modes.values():
            cards = candidate.get("cards")
            if isinstance(cards, Mapping):
                touched.update(card_id for card_id in cards if isinstance(card_id, str))

        cards: list[dict[str, Any]] = []
        for card_id in sorted(touched):
            base = runtime.instances.get(card_id)
            if base is None:
                continue
            override = overrides.get(card_id)
            override = override if isinstance(override, Mapping) else {}
            cards.append(
                {
                    "id": card_id,
                    "x": _int(override.get("x", base.get("x"))),
                    "y": _int(override.get("y", base.get("y"))),
                    "w": _int(override.get("w", base.get("w"))),
                    "h": _int(override.get("h", base.get("h"))),
                    "visible": bool(override.get("visible", base.get("visible", True))),
                }
            )
        return {
            "mode": mode_id,
            "transition_ms": transition,
            "cards": cards,
        }
