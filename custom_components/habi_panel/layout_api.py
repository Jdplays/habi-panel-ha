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

LIBRARY_GET_SCHEMA: Any = {vol.Required("type"): const.WS_TYPE_LIBRARY_GET}

LIBRARY_SAVE_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_SAVE,
    vol.Required("library"): dict,
}

LIBRARY_RESET_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_RESET,
    vol.Optional("display_id"): cv.string,
    vol.Optional("entry_id"): cv.string,
}

LIBRARY_TAILOR_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_TAILOR,
    vol.Required("display_id"): cv.string,
    vol.Required("screen_id"): cv.string,
}

LIBRARY_PROMOTE_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_PROMOTE,
    vol.Required("screen_id"): cv.string,
}

LIBRARY_RESTORE_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_RESTORE,
    vol.Required("screen_id"): cv.string,
    vol.Required("display_id"): cv.string,
}

LIBRARY_DUPLICATE_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_DUPLICATE,
    vol.Required("screen_id"): cv.string,
    vol.Optional("scope"): vol.In(
        (const.SCREEN_SCOPE_GLOBAL, const.SCREEN_SCOPE_LOCAL)
    ),
    vol.Optional("display_id"): cv.string,
}

LIBRARY_DELETE_SCREEN_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_LIBRARY_DELETE_SCREEN,
    vol.Required("screen_id"): cv.string,
}

DYNAMICS_GET_SCHEMA: Any = {vol.Required("type"): const.WS_TYPE_DYNAMICS_GET}

DYNAMICS_TEST_SCHEMA: Any = {
    vol.Required("type"): const.WS_TYPE_DYNAMICS_TEST,
    vol.Required("entry_id"): cv.string,
    vol.Required("screen"): cv.string,
    vol.Required("mode"): cv.string,
    vol.Optional("hold", default=0): vol.All(
        int, vol.Range(min=0, max=const.MAX_RULE_HOLD)
    ),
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
    result = await manager.async_get_library()
    connection.send_result(msg["id"], {"entries": result["panels"]})


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_GET_SCHEMA)
@websocket_api.async_response
async def ws_get_library(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the shared screen library plus per-panel display assignments."""
    manager: SessionManager = hass.data[const.DOMAIN]
    connection.send_result(msg["id"], await manager.async_get_library())


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_SAVE_SCHEMA)
@websocket_api.async_response
async def ws_save_library(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Validate, store, and publish the shared library to every panel."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_save_library(msg["library"])
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_RESET_SCHEMA)
@websocket_api.async_response
async def ws_reset_library(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove one display assignment, or clear the whole library."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_reset_library(
            display_id=msg.get("display_id"),
            entry_id=msg.get("entry_id"),
        )
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_TAILOR_SCHEMA)
@websocket_api.async_response
async def ws_tailor_screen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clone a global screen into a display-local copy."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_tailor_screen(
            msg["display_id"],
            msg["screen_id"],
        )
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_PROMOTE_SCHEMA)
@websocket_api.async_response
async def ws_promote_screen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Promote a local or archived screen to global."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_promote_screen(msg["screen_id"])
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_RESTORE_SCHEMA)
@websocket_api.async_response
async def ws_restore_screen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Restore an archived screen to a logical display."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_restore_screen(
            msg["screen_id"],
            msg["display_id"],
        )
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_DUPLICATE_SCHEMA)
@websocket_api.async_response
async def ws_duplicate_screen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Duplicate a screen as global or display-local."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_duplicate_screen(
            msg["screen_id"],
            msg.get("scope", const.SCREEN_SCOPE_GLOBAL),
            msg.get("display_id"),
        )
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(LIBRARY_DELETE_SCREEN_SCHEMA)
@websocket_api.async_response
async def ws_delete_screen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a screen and repair affected displays."""
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_delete_screen(msg["screen_id"])
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command(DYNAMICS_GET_SCHEMA)
@websocket_api.async_response
async def ws_get_dynamics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the active mode per screen for each panel's runtime."""
    manager: SessionManager = hass.data[const.DOMAIN]
    connection.send_result(msg["id"], {"panels": manager.dynamics_state()})


@websocket_api.require_admin
@websocket_api.websocket_command(DYNAMICS_TEST_SCHEMA)
@websocket_api.async_response
async def ws_test_dynamics(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Preview a screen mode on a live panel."""
    entry = _entry(hass, connection, msg)
    if entry is None:
        return
    manager: SessionManager = hass.data[const.DOMAIN]
    try:
        result = await manager.async_test_mode(
            entry,
            msg["screen"],
            msg["mode"],
            msg.get("hold", 0),
        )
    except LayoutError as err:
        connection.send_error(
            msg["id"], websocket_api.const.ERR_INVALID_FORMAT, str(err)
        )
        return
    connection.send_result(msg["id"], result)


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
                "default_return_after": const.DEFAULT_RETURN_AFTER,
                "max_return_after": const.MAX_RETURN_AFTER,
                "max_library_screens": const.MAX_LIBRARY_SCREENS,
            },
        },
    )


async def async_register_layout_commands(hass: HomeAssistant) -> None:
    """Register the editor's WebSocket commands (called from async_setup)."""
    websocket_api.async_register_command(hass, ws_get_layout)
    websocket_api.async_register_command(hass, ws_save_layout)
    websocket_api.async_register_command(hass, ws_reset_layout)
    websocket_api.async_register_command(hass, ws_list_panels)
    websocket_api.async_register_command(hass, ws_get_library)
    websocket_api.async_register_command(hass, ws_save_library)
    websocket_api.async_register_command(hass, ws_reset_library)
    websocket_api.async_register_command(hass, ws_tailor_screen)
    websocket_api.async_register_command(hass, ws_promote_screen)
    websocket_api.async_register_command(hass, ws_restore_screen)
    websocket_api.async_register_command(hass, ws_duplicate_screen)
    websocket_api.async_register_command(hass, ws_delete_screen)
    websocket_api.async_register_command(hass, ws_get_dynamics)
    websocket_api.async_register_command(hass, ws_test_dynamics)
    websocket_api.async_register_command(hass, ws_get_registry)
