"""Admin WebSocket commands for the layout editor.

These run as an authenticated Home Assistant admin (a future frontend
page), not as a panel: the panel session commands in :mod:`session` stay
system-user-only. Handlers delegate to the same manager methods as the
services, so validation and revision assignment cannot diverge.
"""

from __future__ import annotations

import asyncio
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

PANELS_SCHEMA: Any = {vol.Required("type"): const.WS_TYPE_LAYOUT_PANELS}

REGISTRY_SCHEMA: Any = {vol.Required("type"): const.WS_TYPE_REGISTRY_GET}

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


@websocket_api.require_admin
@websocket_api.websocket_command(PANELS_SCHEMA)
@websocket_api.async_response
async def ws_list_panels(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """List paired panels with the live state the editor needs."""
    manager: SessionManager = hass.data[const.DOMAIN]
    entries: list[ConfigEntry] = list(hass.config_entries.async_entries(const.DOMAIN))
    documents = await asyncio.gather(
        *(manager.async_get_layout(entry) for entry in entries)
    )
    connection.send_result(
        msg["id"],
        {
            "entries": [
                {
                    "entry_id": entry.entry_id,
                    "name": entry.title,
                    "device_id": entry.data.get(const.CONF_DEVICE_ID),
                    **manager.layout_state(entry.entry_id),
                    "has_layout": document is not None,
                    "is_reset": await manager.layout_store.async_is_reset(
                        entry.entry_id
                    ),
                }
                for entry, document in zip(entries, documents, strict=True)
            ]
        },
    )


@websocket_api.require_admin
@websocket_api.websocket_command(REGISTRY_SCHEMA)
@websocket_api.async_response
async def ws_get_registry(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the vendored component registry plus the document limits."""
    manager: SessionManager = hass.data[const.DOMAIN]
    connection.send_result(
        msg["id"],
        {
            **manager.registry.as_dict(),
            "limits": {
                "panel_width": const.PANEL_WIDTH,
                "panel_height": const.PANEL_HEIGHT,
                "max_screens": const.MAX_LAYOUT_SCREENS,
                "max_instances": const.MAX_LAYOUT_INSTANCES,
                "max_bytes": const.MAX_LAYOUT_BYTES,
                "max_screen_id": 32,
                "max_chrome_tabs": const.MAX_CHROME_TABS,
                "max_chrome_tab_label": const.MAX_CHROME_TAB_LABEL,
                "max_chrome_title": const.MAX_CARD_TEXT,
                "max_chrome_icon": const.MAX_CHROME_ICON,
                "chrome_header_widgets": list(const.CHROME_HEADER_WIDGETS),
            },
        },
    )


async def async_register_layout_commands(hass: HomeAssistant) -> None:
    """Register the editor's WebSocket commands (called from async_setup)."""
    websocket_api.async_register_command(hass, ws_get_layout)
    websocket_api.async_register_command(hass, ws_save_layout)
    websocket_api.async_register_command(hass, ws_reset_layout)
    websocket_api.async_register_command(hass, ws_list_panels)
    websocket_api.async_register_command(hass, ws_get_registry)
