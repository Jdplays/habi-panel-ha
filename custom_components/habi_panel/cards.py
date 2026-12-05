"""Per-card layout configuration shared by state, actions, and validation.

A layout instance may carry editor-managed card metadata: a stable card
id, an optional Home Assistant entity, title/subtitle text, and a simple
tap action. The firmware draws the card; this module only describes what
the integration promises to feed and operate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

ENTITY_DOMAINS: dict[str, frozenset[str]] = {
    "main_light_card": frozenset({"light", "switch", "input_boolean", "fan"}),
    "heating_card": frozenset({"climate", "sensor"}),
    "blinds_card": frozenset({"cover"}),
    "media_card": frozenset({"media_player"}),
}

ENTITY_ID = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")
CARD_ACTIONS = frozenset({"none", "toggle", "turn_on", "turn_off", "navigate", "popup"})
POPUP_TYPES = frozenset({"heating"})
CONTROL_DOMAINS = frozenset(
    {"light", "switch", "input_boolean", "fan", "climate", "cover", "media_player"}
)
SERVICE_ACTIONS: dict[str, str] = {
    "toggle": "toggle",
    "turn_on": "turn_on",
    "turn_off": "turn_off",
}
# Direct transport controls on a media card. These are not editor tap
# actions: the firmware's media buttons send them, and they never replace
# the card's configured tap action.
MEDIA_SERVICE_ACTIONS: dict[str, str] = {
    "media_previous": "media_previous_track",
    "media_play_pause": "media_play_pause",
    "media_next": "media_next_track",
}
PANEL_ACTIONS = (
    frozenset(SERVICE_ACTIONS) | frozenset(MEDIA_SERVICE_ACTIONS) | {"set_temperature"}
)

CARD_TITLES = {
    "main_light_card": "Lights",
    "heating_card": "Heating",
    "blinds_card": "Blinds",
    "media_card": "Media",
}


@dataclass(frozen=True, slots=True)
class CardConfig:
    """One card's editable metadata from a layout document."""

    id: str
    component: str
    entity: str | None
    title: str | None
    subtitle: str | None
    action: str
    action_target: str | None
    popup: str | None
    popup_entity: str | None

    @property
    def entity_domain(self) -> str | None:
        """The entity's domain, if one is configured."""
        if self.entity is None:
            return None
        return self.entity.split(".", 1)[0]

    @property
    def control_entity(self) -> str | None:
        """The entity a popup action operates (falls back to the card)."""
        return self.popup_entity or self.entity


def card_supports_entity(component: str) -> bool:
    """Whether the firmware can render live values for this component."""
    return component in ENTITY_DOMAINS


def collect_cards(document: dict[str, Any] | None) -> list[CardConfig]:
    """Every card with an ``id`` in the document, in document order."""
    if not isinstance(document, dict):
        return []
    cards: list[CardConfig] = []
    screens = document.get("screens")
    if not isinstance(screens, list):
        return cards
    for screen in screens:
        if not isinstance(screen, dict):
            continue
        instances = screen.get("instances")
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if not isinstance(instance, dict):
                continue
            card_id = instance.get("id")
            component = instance.get("component")
            if not isinstance(card_id, str) or not isinstance(component, str):
                continue
            if component not in ENTITY_DOMAINS:
                continue
            entity = (
                instance.get("entity")
                if isinstance(instance.get("entity"), str) and instance.get("entity")
                else None
            )
            title = (
                instance.get("title")
                if isinstance(instance.get("title"), str)
                else None
            )
            subtitle = (
                instance["subtitle"]
                if "subtitle" in instance and isinstance(instance.get("subtitle"), str)
                else None
            )
            action = (
                instance.get("action")
                if isinstance(instance.get("action"), str)
                else "none"
            )
            # A card with no entity and no overrides is still the compiled
            # demo card; leave its subject bindings alone.
            if (
                entity is None
                and title is None
                and subtitle is None
                and action not in {"navigate", "popup"}
            ):
                continue
            cards.append(
                CardConfig(
                    id=card_id,
                    component=component,
                    entity=entity,
                    title=title,
                    subtitle=subtitle,
                    action=action,
                    action_target=(
                        instance.get("action_target")
                        if isinstance(instance.get("action_target"), str)
                        else None
                    ),
                    popup=(
                        instance.get("popup")
                        if isinstance(instance.get("popup"), str)
                        else None
                    ),
                    popup_entity=(
                        instance.get("popup_entity")
                        if isinstance(instance.get("popup_entity"), str)
                        else None
                    ),
                )
            )
    return cards


def cards_by_id(document: dict[str, Any] | None) -> dict[str, CardConfig]:
    """Index a document's cards by their stable id."""
    return {card.id: card for card in collect_cards(document)}


def action_service(action: str) -> str | None:
    """The ``homeassistant`` service for a simple card action."""
    return SERVICE_ACTIONS.get(action)


def media_service(action: str) -> str | None:
    """The ``media_player`` service for a transport control action."""
    return MEDIA_SERVICE_ACTIONS.get(action)
