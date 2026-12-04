"""Home Assistant-owned card data for the panel layout.

The panel owns the relays. Everything else on the glass — lights,
climate, covers, titles, room subtitles — is formatted here from Home
Assistant entities and pushed as compact per-card values. The layout
document decides which entity and action belong to each card; nothing is
mapped globally, so a panel can show several lights or covers.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import cards, const

UNAVAILABLE = frozenset({"unavailable", "unknown"})
ACTIVE_STATES = frozenset(
    {"on", "open", "opening", "closing", "heat", "cool", "fan_only"}
)
MAX_TEXT = 48


def _text(value: Any) -> str:
    text = str(value).strip()
    return text[:MAX_TEXT]


def _temperature(value: Any, unit: str) -> str:
    try:
        number = round(float(value), 1)
    except TypeError, ValueError:
        return str(value)
    if number == int(number):
        number = int(number)
    return f"{number}{unit}" if unit else str(number)


def _clock(value: Any) -> str | None:
    """Format media position/duration as m:ss or h:mm:ss."""
    try:
        seconds = max(0, int(float(value)))
    except TypeError, ValueError, OverflowError:
        return None
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _unit(hass: HomeAssistant, attributes: dict[str, Any]) -> str:
    unit = attributes.get("temperature_unit")
    if isinstance(unit, str) and unit:
        return unit
    return str(getattr(hass.config.units, "temperature_unit", "°C"))


def _entity_area_id(hass: HomeAssistant, entity_id: str) -> str | None:
    """The entity's own area, falling back to its device's area."""
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id is not None:
        return entry.area_id
    if entry.device_id is None:
        return None
    device = dr.async_get(hass).async_get(entry.device_id)
    return device.area_id if device is not None else None


def _panel_area_id(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    device = dr.async_get(hass).async_get_device_by_identifier(
        (const.DOMAIN, entry.data[const.CONF_DEVICE_ID]),
        entry.entry_id,
    )
    return device.area_id if device is not None else None


def _area_name(hass: HomeAssistant, area_id: str | None) -> str | None:
    if area_id is None:
        return None
    area = ar.async_get(hass).async_get_area(area_id)
    return area.name if area is not None else None


def _temperature_sensor(state: Any) -> bool:
    unit = state.attributes.get("unit_of_measurement")
    return state.attributes.get("device_class") == "temperature" or (
        isinstance(unit, str) and unit.startswith("°")
    )


def collect_header(document: dict[str, Any] | None) -> dict[str, str | None]:
    """The header entity overrides from the layout, if any."""
    if not isinstance(document, dict):
        return {}
    chrome = document.get("chrome")
    if not isinstance(chrome, dict):
        return {}
    header = chrome.get("header")
    if not isinstance(header, dict):
        return {}
    return {
        key: header[key]
        for key in ("weather_entity", "indoor_entity", "outdoor_entity")
        if isinstance(header.get(key), str) and header.get(key)
    }


def resolve_header_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    config: dict[str, str | None],
) -> dict[str, str | None]:
    """Resolve explicit header entities, with panel-area auto-detection."""
    weather_entity = config.get("weather_entity")
    if weather_entity is None:
        weather_entities = sorted(
            state.entity_id for state in hass.states.async_all("weather")
        )
        weather_entity = weather_entities[0] if weather_entities else None

    indoor_entity = config.get("indoor_entity")
    if indoor_entity is None:
        panel_area = _panel_area_id(hass, entry)
        if panel_area is not None:
            candidates = sorted(
                state.entity_id
                for state in hass.states.async_all("sensor")
                if _temperature_sensor(state)
                and _entity_area_id(hass, state.entity_id) == panel_area
            )
            indoor_entity = candidates[0] if candidates else None

    return {
        "weather_entity": weather_entity,
        "indoor_entity": indoor_entity,
        "outdoor_entity": config.get("outdoor_entity"),
    }


def header_payload(
    hass: HomeAssistant,
    entry: ConfigEntry,
    config: dict[str, str | None],
) -> dict[str, Any]:
    """Format the clock, weather and temperatures for the header."""
    resolved = resolve_header_entities(hass, entry, config)
    weather = (
        hass.states.get(resolved["weather_entity"])
        if resolved["weather_entity"]
        else None
    )
    indoor = (
        hass.states.get(resolved["indoor_entity"])
        if resolved["indoor_entity"]
        else None
    )
    outdoor = (
        hass.states.get(resolved["outdoor_entity"])
        if resolved["outdoor_entity"]
        else None
    )

    def state_temperature(state: Any) -> str | None:
        if state is None:
            return None
        unit = state.attributes.get("unit_of_measurement")
        if not isinstance(unit, str):
            unit = ""
        return _temperature(state.state, unit)

    inside_text = state_temperature(indoor)
    outside_text = state_temperature(outdoor)
    if outside_text is None and weather is not None:
        value = weather.attributes.get("temperature")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            outside_text = _temperature(value, _unit(hass, weather.attributes))

    now = dt_util.now()
    date_text = now.strftime("%a %d %b")
    time_text = now.strftime("%H:%M")
    room = _area_name(hass, _panel_area_id(hass, entry)) or ""
    return {
        "time": time_text,
        "date": date_text,
        "date_time": f"{date_text} · {time_text}",
        "inside": inside_text or "—",
        "outside": outside_text or "—",
        "weather": weather.state if weather is not None else "",
        "room": room,
    }


def card_subtitle(
    hass: HomeAssistant,
    entry: ConfigEntry,
    card: cards.CardConfig,
) -> str:
    """Resolve a card's subtitle, including the same-room suppression.

    An explicit subtitle (including an empty string) wins. A media card
    defaults to the current track's artist/album. Otherwise the entity's
    area is shown only when it differs from the panel's own area.
    """
    if card.subtitle is not None:
        return _text(card.subtitle)
    if card.component == "media_card" and card.entity is not None:
        state = hass.states.get(card.entity)
        if state is not None:
            for key in ("media_artist", "media_album_name"):
                value = state.attributes.get(key)
                if isinstance(value, str) and value.strip():
                    return _text(value)
    if card.entity is None:
        return ""
    entity_area = _entity_area_id(hass, card.entity)
    panel_area = _panel_area_id(hass, entry)
    if entity_area is None or entity_area == panel_area:
        return ""
    return _text(_area_name(hass, entity_area) or "")


def card_title(
    hass: HomeAssistant,
    card: cards.CardConfig,
) -> str:
    """The card heading: explicit title, media title, entity name, or component."""
    if card.title is not None and card.title.strip():
        return _text(card.title)
    state = hass.states.get(card.entity) if card.entity else None
    if state is not None:
        if card.component == "media_card":
            media_title = state.attributes.get("media_title")
            if isinstance(media_title, str) and media_title.strip():
                return _text(media_title)
        friendly = state.attributes.get("friendly_name")
        if isinstance(friendly, str) and friendly:
            return _text(friendly)
    return cards.CARD_TITLES.get(
        card.component, card.component.replace("_", " ").title()
    )


def _light_values(state: Any) -> dict[str, Any]:
    attributes = state.attributes
    brightness = attributes.get("brightness")
    on = 0 if state.state in UNAVAILABLE or state.state == "off" else 1
    if isinstance(brightness, (int, float)) and not isinstance(brightness, bool):
        value = f"{round(float(brightness) * 100 / 255)}%"
    elif on:
        value = "On"
    else:
        value = "Off"
    return {"on": on, "value": value}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _heating_values(hass: HomeAssistant, card: cards.CardConfig) -> dict[str, Any]:
    state = hass.states.get(card.entity) if card.entity else None
    control = hass.states.get(card.popup_entity) if card.popup_entity else None
    if control is None and state is not None and state.entity_id.startswith("climate."):
        control = state
    if state is None and control is None:
        return {"on": 0, "value": "Unavailable", "enabled": 0}

    control_attributes = control.attributes if control is not None else {}
    state_attributes = state.attributes if state is not None else {}
    unit = _unit(hass, control_attributes or state_attributes)

    if state is None:
        current = control_attributes.get("current_temperature")
        value = "Unavailable"
    elif state.entity_id.startswith("climate."):
        current = state.attributes.get("current_temperature")
        value = (
            _temperature(current, unit)
            if current is not None
            else state.state.replace("_", " ").title()
        )
    else:
        sensor_unit = state.attributes.get("unit_of_measurement")
        if not isinstance(sensor_unit, str):
            sensor_unit = ""
        separator = "" if not sensor_unit or sensor_unit.startswith("°") else " "
        value = f"{state.state}{separator}{sensor_unit}".strip()
        current = _number(state.state)

    target = control_attributes.get("temperature")
    action = control_attributes.get("hvac_action")
    active = control is not None and (
        control.state == "heat" or action in {"heating", "preheating"}
    )
    enabled = (
        control is not None
        and control.state not in UNAVAILABLE
        and control.state != "off"
    )
    if target is not None:
        target_text = f"Target {_temperature(target, unit)}"
    elif isinstance(action, str) and action:
        target_text = action.replace("_", " ").title()
    elif control is not None:
        target_text = control.state.replace("_", " ").title()
    else:
        target_text = ""

    values: dict[str, Any] = {
        "on": 1 if active else 0,
        "value": value,
        "enabled": 1 if enabled else 0,
    }
    if target_text:
        values["target"] = target_text
    if isinstance(current, (int, float)) and not isinstance(current, bool):
        values["current"] = round(float(current) * 10)
    if isinstance(target, (int, float)) and not isinstance(target, bool):
        values["target_value"] = round(float(target) * 10)
    return values


def _cover_values(state: Any) -> dict[str, Any]:
    attributes = state.attributes
    position = attributes.get("current_position")
    if position is None:
        position = attributes.get("position")
    moving = state.state in {"opening", "closing"}
    closed = state.state == "closed" or position == 0
    value = (
        f"{int(position)}%"
        if isinstance(position, (int, float))
        else state.state.title()
    )
    return {
        "on": 1 if moving else 0,
        "value": value,
        "moving": 1 if moving else 0,
        "closed": 1 if closed else 0,
    }


def _media_values(hass: HomeAssistant, card: cards.CardConfig) -> dict[str, Any]:
    """Playback state and progress for a media_player-backed card."""
    state = hass.states.get(card.entity) if card.entity else None
    if state is None:
        return {"on": 0, "value": "Unavailable"}
    playing = state.state == "playing"
    values: dict[str, Any] = {
        "on": 1 if playing else 0,
        "value": state.state.replace("_", " ").title(),
    }

    position = _number(state.attributes.get("media_position"))
    duration = _number(state.attributes.get("media_duration"))
    updated = state.attributes.get("media_position_updated_at")
    if playing and position is not None and isinstance(updated, dt.datetime):
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=dt.UTC)
        elapsed = (dt_util.utcnow() - updated).total_seconds()
        if elapsed > 0:
            position += elapsed

    if position is not None and duration and duration > 0:
        values["progress"] = f"{_clock(position)} / {_clock(duration)}"
        values["progress_pct"] = max(0, min(100, round(position * 100 / duration)))
    elif duration:
        values["progress"] = _clock(duration)
    return values


def card_values(hass: HomeAssistant, card: cards.CardConfig) -> dict[str, Any]:
    """The values for one card, or a compact unavailable state."""
    if card.component == "heating_card":
        return _heating_values(hass, card)
    if card.component == "media_card":
        return _media_values(hass, card)
    if card.entity is None:
        return {}
    state = hass.states.get(card.entity)
    if state is None:
        return {"on": 0, "value": "Unavailable"}
    if card.component == "main_light_card":
        return _light_values(state)
    if card.component == "blinds_card":
        return _cover_values(state)
    return {"on": 1 if state.state in ACTIVE_STATES else 0, "value": state.state}


def card_payload(
    hass: HomeAssistant,
    entry: ConfigEntry,
    card: cards.CardConfig,
) -> dict[str, Any]:
    """One card's display payload for the ``cards`` session message."""
    return {
        "id": card.id,
        "title": card_title(hass, card),
        "subtitle": card_subtitle(hass, entry, card),
        "values": card_values(hass, card),
    }


def cards_payload(
    hass: HomeAssistant,
    entry: ConfigEntry,
    selected: list[cards.CardConfig],
) -> list[dict[str, Any]]:
    """Format several cards for one push."""
    return [card_payload(hass, entry, card) for card in selected]
