"""Relay switches for a Habi Panel.

The panel owns the physical relays and their state. These entities are
the Home Assistant view of that hardware: they mirror the panel's
reports, and a service call here sends a state delta to the panel, which
then drives the GPIO. While the panel is offline the entities are
unavailable but keep their last known state.
"""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import const
from .session import SessionManager, relay_signal


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one switch per relay the panel advertised."""
    manager: SessionManager = hass.data[const.DOMAIN]
    async_add_entities(
        HabiPanelRelaySwitch(manager, entry, relay)
        for relay in range(manager.relay_count(entry))
    )


class HabiPanelRelaySwitch(SwitchEntity):
    """One physical relay on a paired panel."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        manager: SessionManager,
        entry: ConfigEntry,
        relay: int,
    ) -> None:
        self._manager = manager
        self._entry = entry
        self._relay = relay
        device_id = entry.data[const.CONF_DEVICE_ID]
        self._attr_unique_id = f"{device_id}_relay_{relay + 1}"
        self._attr_name = f"Relay {relay + 1}"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(const.DOMAIN, self._entry.data[const.CONF_DEVICE_ID])},
            name=self._entry.title,
            manufacturer="Habi",
            model="ESP32-P4 touch panel",
        )

    @property
    def available(self) -> bool:
        """A relay cannot be operated while its panel session is down."""
        return self._manager.is_connected(self._entry.entry_id)

    @property
    def is_on(self) -> bool:
        return self._manager.relay_states(self._entry.entry_id)[self._relay]

    async def async_turn_on(self, **kwargs) -> None:
        await self._manager.async_set_relay(self._entry, self._relay, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._manager.async_set_relay(self._entry, self._relay, False)

    async def async_added_to_hass(self) -> None:
        """Refresh whenever the panel reports a state change."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                relay_signal(self._entry.entry_id),
                self.async_write_ha_state,
            )
        )
