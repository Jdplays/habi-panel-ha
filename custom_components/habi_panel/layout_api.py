"""Admin WebSocket commands for the layout editor.

These run as an authenticated Home Assistant admin (a future frontend
page), not as a panel: the panel session commands in :mod:`session` stay
system-user-only. Handlers delegate to the same manager methods as the
services, so validation and revision assignment cannot diverge.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from . import const
from .layout import LayoutError
from .session import SessionManager

GET_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LAYOUT_GET,
    vol.Required("entry_id"): cv.string,
}

SAVE_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LAYOUT_SAVE,
    vol.Required("entry_id"): cv.string,
    vol.Required("layout"): dict,
}

RESET_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LAYOUT_RESET,
    vol.Required("entry_id"): cv.string,
}


def _entry(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> ConfigEntry | None:
    """Look up the target entry, answering the error itself on failure."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != const.DOMAIN:
        connection.send_error(
            msg["id"],
            websocket_api.const.ERR_NOT_FOUND,
            f"Unknown Habi Panel entry: {msg['entry_id']}",
        )
        return None
    return entry


@websocket_api.require_admin
@websocket_api.websocket_command(GET_SCHEMA)
@websocket_api.async_response
async def ws_get_layout(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the stored document (or ``null`` when HA has none)."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    manager: SessionManager = hass.data[const.DOMAIN]
    connection.send_result(
        msg["id"],
        {
            **manager.layout_state(entry.entry_id),
            "layout": await manager.async_get_layout(entry),
        },
    )


@websocket_api.require_admin
@websocket_api.websocket_command(SAVE_SCHEMA)
@websocket_api.async_response
async def ws_save_layout(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Validate, store, and push a document; answer with the assigned revision."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        document, pushed = await manager.async_save_layout(entry, msg["layout"])
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], {"layout": document, "pushed": pushed})


@websocket_api.require_admin
@websocket_api.websocket_command(RESET_SCHEMA)
@websocket_api.async_response
async def ws_reset_layout(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Drop the stored document and tell a live panel to revert."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    manager: SessionManager = hass.data[const.DOMAIN]
    connection.send_result(
        msg["id"], {"pushed": await manager.async_reset_layout(entry)}
    )


async def async_register_layout_commands(hass: HomeAssistant) -> None:
    """Register the editor's WebSocket commands (called from async_setup)."""
    websocket_api.async_register_command(hass, ws_get_layout)
    websocket_api.async_register_command(hass, ws_save_layout)
    websocket_api.async_register_command(hass, ws_reset_layout)
