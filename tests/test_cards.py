"""Per-card live values, titles, area subtitles, and tap actions."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, ServiceRegistry
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import cards, const
from custom_components.habi_panel.session import SessionManager


def _document(device_id: str, **card: Any) -> dict[str, Any]:
    instance: dict[str, Any] = {
        "component": "main_light_card",
        "id": "card_light",
        "entity": "light.kitchen",
        "x": 24,
        "y": 196,
        "w": 672,
        "h": 148,
    }
    instance.update(card)
    return {
        "schema_version": 1,
        "revision": 1,
        "device": device_id,
        "screens": [{"id": "home", "instances": [instance]}],
    }


def _panel_device(hass: HomeAssistant, entry: MockConfigEntry):
    device = dr.async_get(hass).async_get_device_by_identifier(
        (const.DOMAIN, entry.data[const.CONF_DEVICE_ID]), entry.entry_id
    )
    assert device is not None
    return device


def _light(hass: HomeAssistant, area_id: str | None = None) -> str:
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "light", "demo", "kitchen", suggested_object_id="kitchen"
    )
    if area_id is not None:
        registry.async_update_entity(entry.entity_id, area_id=area_id)
    hass.states.async_set(
        entry.entity_id,
        "on",
        {"brightness": 128, "friendly_name": "Kitchen lights"},
    )
    return entry.entity_id


async def _hello(conn, device_id: str) -> None:
    await conn.send(const.TYPE_HELLO, device=device_id)


async def test_hello_pushes_card_titles_values_and_same_room_subtitle(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    area_registry: ar.AreaRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A card gets its entity title, brightness, and no redundant room label."""
    kitchen = area_registry.async_create("Kitchen")
    entity_id = _light(hass, kitchen.id)
    device_registry.async_update_device(
        _panel_device(hass, paired_panel).id, area_id=kitchen.id
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID], entity=entity_id),
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)

    assert (await conn.next_message())["type"] == const.TYPE_BOOTSTRAP
    cards = await conn.next_message()
    assert cards["type"] == const.TYPE_CARDS
    assert cards["cards"] == [
        {
            "id": "card_light",
            "title": "Kitchen lights",
            "subtitle": "",
            "values": {"on": 1, "value": "50%"},
        }
    ]
    await conn.close()


async def test_different_room_is_shown_as_the_subtitle(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    area_registry: ar.AreaRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A card for another room keeps that room as its subtitle."""
    kitchen = area_registry.async_create("Kitchen")
    living = area_registry.async_create("Living Room")
    entity_id = _light(hass, kitchen.id)
    device_registry.async_update_device(
        _panel_device(hass, paired_panel).id, area_id=living.id
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID], entity=entity_id),
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()  # bootstrap
    cards = await conn.next_message()
    assert cards["cards"][0]["subtitle"] == "Kitchen"
    await conn.close()


async def test_explicit_subtitle_overrides_the_room_rule(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
    area_registry: ar.AreaRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    kitchen = area_registry.async_create("Kitchen")
    entity_id = _light(hass, kitchen.id)
    device_registry.async_update_device(
        _panel_device(hass, paired_panel).id, area_id=kitchen.id
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            entity=entity_id,
            title="Counter lights",
            subtitle="Under cabinet",
        ),
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()
    cards = await conn.next_message()
    assert cards["cards"][0]["title"] == "Counter lights"
    assert cards["cards"][0]["subtitle"] == "Under cabinet"
    await conn.close()


async def test_entity_changes_push_updated_card_values(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    entity_id = _light(hass)
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(paired_panel.data[const.CONF_DEVICE_ID], entity=entity_id),
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()
    assert (await conn.next_message())["cards"][0]["values"]["on"] == 1

    hass.states.async_set(entity_id, "off", {"friendly_name": "Kitchen lights"})
    await hass.async_block_till_done()
    cards = await conn.next_message_of_type(const.TYPE_CARDS)
    assert cards is not None
    assert cards["cards"][0]["values"] == {"on": 0, "value": "Off"}
    await conn.close()


async def test_card_action_operates_the_mapped_entity(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    entity_id = _light(hass)
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            entity=entity_id,
            action="toggle",
        ),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()  # bootstrap
    await conn.next_message()  # cards
    await conn.send(const.TYPE_STATUS, health="ok")

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(
            const.TYPE_ACTION, card="card_light", action="toggle"
        )
    assert response["success"] is True
    call.assert_awaited_once_with(
        "homeassistant",
        "toggle",
        {"entity_id": entity_id},
        blocking=True,
    )
    await conn.close()


async def test_heating_popup_sets_temperature(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    registry = er.async_get(hass)
    climate = registry.async_get_or_create(
        "climate", "demo", "living", suggested_object_id="living"
    )
    hass.states.async_set(
        climate.entity_id,
        "heat",
        {
            "friendly_name": "Living climate",
            "current_temperature": 21.5,
            "temperature": 22,
            "temperature_unit": "°C",
        },
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            component="heating_card",
            entity=climate.entity_id,
            action="popup",
            popup="heating",
            x=24,
            y=196,
            w=324,
            h=244,
        ),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()  # bootstrap
    await conn.next_message()  # cards

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(
            const.TYPE_ACTION,
            card="card_light",
            action="set_temperature",
            value=23.5,
        )
    assert response["success"] is True
    call.assert_awaited_once_with(
        "climate",
        "set_temperature",
        {"entity_id": climate.entity_id, "temperature": 23.5},
        blocking=True,
    )
    await conn.close()


async def test_sensor_heating_card_uses_separate_control_climate(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    registry = er.async_get(hass)
    sensor = registry.async_get_or_create(
        "sensor", "demo", "office_heating", suggested_object_id="office_heating"
    )
    climate = registry.async_get_or_create(
        "climate", "demo", "office", suggested_object_id="office"
    )
    hass.states.async_set(
        sensor.entity_id,
        "21.5",
        {"friendly_name": "Office Heating", "unit_of_measurement": "°C"},
    )
    hass.states.async_set(
        climate.entity_id,
        "heat",
        {
            "friendly_name": "Office Thermostat",
            "current_temperature": 21,
            "temperature": 22,
            "hvac_action": "heating",
            "temperature_unit": "°C",
        },
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            component="heating_card",
            entity=sensor.entity_id,
            action="popup",
            popup="heating",
            popup_entity=climate.entity_id,
            x=24,
            y=196,
            w=324,
            h=244,
        ),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()  # bootstrap
    payload = (await conn.next_message())["cards"][0]
    assert payload["values"] == {
        "on": 1,
        "value": "21.5°C",
        "target": "Target 22°C",
        "enabled": 1,
        "current": 215,
        "target_value": 220,
    }

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(
            const.TYPE_ACTION,
            card="card_light",
            action="set_temperature",
            value=23.5,
        )
    assert response["success"] is True
    call.assert_awaited_once_with(
        "climate",
        "set_temperature",
        {"entity_id": climate.entity_id, "temperature": 23.5},
        blocking=True,
    )
    await conn.close()


async def test_blank_heating_popup_is_allowed_as_preview(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            component="heating_card",
            entity=None,
            action="popup",
            popup="heating",
            x=24,
            y=196,
            w=324,
            h=244,
        ),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()  # bootstrap
    card = (await conn.next_message())["cards"][0]
    assert card["values"] == {"on": 0, "value": "Unavailable", "enabled": 0}
    await conn.close()


async def test_card_action_must_match_the_layout(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    entity_id = _light(hass)
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel,
        _document(
            paired_panel.data[const.CONF_DEVICE_ID],
            entity=entity_id,
            action="turn_on",
        ),
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()
    await conn.next_message()

    with patch.object(ServiceRegistry, "async_call", new_callable=AsyncMock) as call:
        response = await conn.send(
            const.TYPE_ACTION, card="card_light", action="toggle"
        )
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    call.assert_not_awaited()
    await conn.close()


async def test_unknown_card_action_is_rejected(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)

    response = await conn.send(const.TYPE_ACTION, card="missing", action="toggle")
    assert response["success"] is False
    assert response["error"]["code"] == const.ERR_UNKNOWN_CARD
    await conn.close()


async def test_climate_and_cover_values_are_formatted(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """The heating and cover cards receive their component-specific values."""
    entity_registry = er.async_get(hass)
    climate = entity_registry.async_get_or_create(
        "climate", "demo", "living", suggested_object_id="living"
    )
    cover = entity_registry.async_get_or_create(
        "cover", "demo", "blinds", suggested_object_id="blinds"
    )
    hass.states.async_set(
        climate.entity_id,
        "heat",
        {
            "friendly_name": "Living climate",
            "current_temperature": 21.5,
            "temperature": 22,
            "hvac_action": "heating",
            "temperature_unit": "°C",
        },
    )
    hass.states.async_set(
        cover.entity_id,
        "opening",
        {"friendly_name": "Living blinds", "current_position": 75},
    )
    document = {
        "schema_version": 1,
        "revision": 1,
        "device": paired_panel.data[const.CONF_DEVICE_ID],
        "screens": [
            {
                "id": "home",
                "instances": [
                    {
                        "component": "heating_card",
                        "id": "card_climate",
                        "entity": climate.entity_id,
                        "x": 24,
                        "y": 196,
                        "w": 324,
                        "h": 244,
                    },
                    {
                        "component": "blinds_card",
                        "id": "card_cover",
                        "entity": cover.entity_id,
                        "x": 364,
                        "y": 196,
                        "w": 332,
                        "h": 244,
                    },
                ],
            }
        ],
    }
    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(paired_panel, document)

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.next_message()
    cards = {card["id"]: card for card in (await conn.next_message())["cards"]}

    assert cards["card_climate"]["values"] == {
        "on": 1,
        "value": "21.5°C",
        "target": "Target 22°C",
        "enabled": 1,
        "current": 215,
        "target_value": 220,
    }
    assert cards["card_cover"]["values"] == {
        "on": 1,
        "value": "75%",
        "moving": 1,
        "closed": 0,
    }
    await conn.close()


def test_id_only_cards_keep_the_demo_bindings() -> None:
    """A freshly placed card must not be turned into "Unavailable"."""
    document = {
        "screens": [
            {
                "instances": [
                    {"component": "main_light_card", "id": "card_new"},
                    {
                        "component": "main_light_card",
                        "id": "card_titled",
                        "title": "Desk lamp",
                    },
                ]
            }
        ]
    }
    found = cards.collect_cards(document)
    assert [card.id for card in found] == ["card_titled"]
