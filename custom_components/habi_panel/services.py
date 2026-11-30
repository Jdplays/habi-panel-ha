"""Admin services for reading and editing panel layouts.

The panel session's custom commands are system-user-only (only the
panel's own token may reach them). These services are the Home
Assistant-user surface: an admin can fetch, save, or reset a panel's
layout. The future editor page uses the equivalent WebSocket commands
in :mod:`layout_api`.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv

from . import const
from .layout import LayoutError
from .session import SessionManager

ENTRY_SCHEMA = vol.Schema({vol.Required("entry_id"): cv.string})
SAVE_SCHEMA = ENTRY_SCHEMA.extend({vol.Required("layout"): dict})


async def _require_admin(hass: HomeAssistant, context: Context) -> None:
    """Reject a non-admin user; accept integration/internal calls."""
    if context.user_id is None:
        return
    user = await hass.auth.async_get_user(context.user_id)
    if user is None or not user.is_admin:
        raise Unauthorized(context=context)


def entry_for(hass: HomeAssistant, entry_id: str) -> ConfigEntry:
    """Resolve a layout target or raise a service validation error."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != const.DOMAIN:
        raise ServiceValidationError(f"Unknown Habi Panel entry: {entry_id}")
    return entry


async def async_register_services(hass: HomeAssistant) -> None:
    """Register the layout services once per HA instance."""
    if hass.services.has_service(const.DOMAIN, const.SERVICE_SAVE_LAYOUT):
        return

    async def handle_save(call: ServiceCall) -> dict[str, Any]:
        await _require_admin(hass, call.context)
        manager: SessionManager = hass.data[const.DOMAIN]
        entry = entry_for(hass, call.data["entry_id"])
        try:
            document, pushed = await manager.async_save_layout(
                entry, call.data["layout"]
            )
        except LayoutError as err:
            raise ServiceValidationError(str(err)) from err
        return {"layout": document, "pushed": pushed}

    async def handle_get(call: ServiceCall) -> dict[str, Any]:
        await _require_admin(hass, call.context)
        manager: SessionManager = hass.data[const.DOMAIN]
        entry = entry_for(hass, call.data["entry_id"])
        return {
            **manager.layout_state(entry.entry_id),
            "layout": await manager.async_get_layout(entry),
        }

    async def handle_reset(call: ServiceCall) -> dict[str, Any]:
        await _require_admin(hass, call.context)
        manager: SessionManager = hass.data[const.DOMAIN]
        entry = entry_for(hass, call.data["entry_id"])
        return {"pushed": await manager.async_reset_layout(entry)}

    hass.services.async_register(
        const.DOMAIN,
        const.SERVICE_SAVE_LAYOUT,
        handle_save,
        schema=SAVE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        const.DOMAIN,
        const.SERVICE_GET_LAYOUT,
        handle_get,
        schema=ENTRY_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        const.DOMAIN,
        const.SERVICE_RESET_LAYOUT,
        handle_reset,
        schema=ENTRY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
