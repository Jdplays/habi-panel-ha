"""Live relay state and panel commands (phase 2).

The panel owns the relays: it reports their state on connect and after a
local tap, and Home Assistant sends state deltas when its switch
entities are operated. The test-command card exercises the command path
on an unrelated entity.
"""

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_setup_component,
)

from custom_components.habi_panel import const


async def _connect_and_hello(hass, connect_panel, panel_identity):
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await conn.send(
        const.TYPE_HELLO,
        device=panel_identity.device_id,
        capabilities={const.CAP_RELAYS: 2},
    )
    await hass.async_block_till_done()
    return conn


def _relay_entity_id(hass: HomeAssistant, entry: MockConfigEntry, relay: int) -> str:
    device_id = entry.data[const.CONF_DEVICE_ID]
    entity_id = er.async_get(hass).async_get_entity_id(
        "switch", const.DOMAIN, f"{device_id}_relay_{relay}"
    )
    assert entity_id is not None
    return entity_id


async def test_two_relay_entities_are_created(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    """The default panel advertises two relays, so two switches exist."""
    registry = er.async_get(hass)
    unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(registry, paired_panel.entry_id)
    }
    device_id = paired_panel.data[const.CONF_DEVICE_ID]
    assert unique_ids == {f"{device_id}_relay_1", f"{device_id}_relay_2"}


async def test_capabilities_set_the_relay_count(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A panel that advertises three relays gets three entities."""
    hass.config_entries.async_update_entry(
        paired_panel,
        data={
            **paired_panel.data,
            const.CONF_CAPABILITIES: {const.CAP_RELAYS: 3},
        },
    )
    assert await hass.config_entries.async_reload(paired_panel.entry_id)
    await hass.async_block_till_done()

    unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(
            er.async_get(hass), paired_panel.entry_id
        )
    }
    device_id = paired_panel.data[const.CONF_DEVICE_ID]
    assert unique_ids == {f"{device_id}_relay_{relay}" for relay in (1, 2, 3)}


async def test_entities_are_unavailable_until_the_panel_connects(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    entity_id = _relay_entity_id(hass, paired_panel, 1)
    assert hass.states.get(entity_id).state is STATE_UNAVAILABLE

    conn = await _connect_and_hello(hass, connect_panel, panel_identity)
    assert hass.states.get(entity_id).state is STATE_OFF

    await conn.close()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state is STATE_UNAVAILABLE


async def test_panel_state_report_updates_the_switch(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)

    await conn.send(const.TYPE_RELAY_STATE, relays=[False, True])
    await hass.async_block_till_done()

    assert hass.states.get(_relay_entity_id(hass, paired_panel, 1)).state is STATE_OFF
    assert hass.states.get(_relay_entity_id(hass, paired_panel, 2)).state is STATE_ON
    await conn.close()


async def test_home_assistant_switch_sends_a_state_delta(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """Operating the HA entity tells the panel to drive the relay."""
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)
    entity_id = _relay_entity_id(hass, paired_panel, 1)

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()

    message = await conn.next_message()
    assert message == {"type": const.TYPE_STATE, "relays": [True, False]}
    assert hass.states.get(entity_id).state is STATE_ON
    await conn.close()


async def test_offline_switch_service_call_fails(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A switch that is unavailable must not pretend the relay moved."""
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)
    await conn.close()
    await hass.async_block_till_done()

    entity_id = _relay_entity_id(hass, paired_panel, 1)
    assert hass.states.get(entity_id).state is STATE_UNAVAILABLE
    # Home Assistant skips unavailable targets, so the entity stays
    # unavailable and the panel is never told to move the relay.
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    assert hass.states.get(entity_id).state is STATE_UNAVAILABLE


async def test_test_command_toggles_the_configured_entity(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    assert await async_setup_component(
        hass,
        "input_boolean",
        {"input_boolean": {"lamp": {"name": "Lamp"}}},
    )
    calls = []

    async def _toggle(call) -> None:
        calls.append(call)

    # The test harness does not install homeassistant.toggle; record the
    # call rather than relying on the core service being set up.
    hass.services.async_register("homeassistant", "toggle", _toggle)
    hass.config_entries.async_update_entry(
        paired_panel,
        options={const.CONF_TEST_ENTITY: "input_boolean.lamp"},
    )
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)

    response = await conn.send(const.TYPE_COMMAND, command="test")

    assert response is not None
    assert response["type"] == "result"
    assert response["success"] is True, response
    assert [call.data["entity_id"] for call in calls] == ["input_boolean.lamp"]
    # The test command runs as the integration, not as the panel's
    # system user (which has no entity permissions).
    assert calls[0].context.user_id is None
    await conn.close()


async def test_test_command_without_a_configured_entity(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)

    response = await conn.send(const.TYPE_COMMAND, command="test")

    assert response is not None
    assert response["success"] is False
    assert response["error"]["code"] == const.ERR_TEST_NOT_CONFIGURED
    await conn.close()


async def test_test_command_with_a_missing_entity(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    hass.config_entries.async_update_entry(
        paired_panel,
        options={const.CONF_TEST_ENTITY: "input_boolean.gone"},
    )
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)

    response = await conn.send(const.TYPE_COMMAND, command="test")

    assert response is not None
    assert response["success"] is False
    assert response["error"]["code"] == const.ERR_TEST_TARGET_MISSING
    await conn.close()


async def test_relay_count_mismatch_is_rejected(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect_and_hello(hass, connect_panel, panel_identity)

    response = await conn.send(const.TYPE_RELAY_STATE, relays=[True])

    assert response is not None
    assert response["success"] is False
    assert response["error"]["code"] == const.ERR_RELAY_COUNT_MISMATCH
    await conn.close()


async def test_options_flow_sets_the_test_entity(
    hass: HomeAssistant, paired_panel: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(paired_panel.entry_id)
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {const.CONF_TEST_ENTITY: "input_boolean.lamp"}
    )
    await hass.async_block_till_done()

    assert result["type"] == "create_entry"
    assert paired_panel.options[const.CONF_TEST_ENTITY] == "input_boolean.lamp"
