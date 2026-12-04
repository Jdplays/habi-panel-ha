"""The WYSIWYG editor surface: panel registration and admin WS helpers."""

from __future__ import annotations

from typing import Any

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.habi_panel import const, editor
from custom_components.habi_panel.registry import load_registry
from custom_components.habi_panel.session import SessionManager


def _document(device_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "revision": 1,
        "device": device_id,
        "screens": [
            {
                "id": "home",
                "instances": [
                    {"component": "context_header", "pinned": True},
                    {"component": "navigation_dock", "pinned": True},
                ],
            }
        ],
    }


def test_panel_options_skip_unsupported_arguments() -> None:
    """Older HA cores reject unknown keyword arguments to the panel call."""
    assert editor.panel_options({}) == {}
    assert editor.panel_options({"config_panel_domain": object()}) == {
        "config_panel_domain": const.DOMAIN
    }
    assert editor.panel_options(
        {"config_panel_domain": object(), "handle_safe_area": object()}
    ) == {
        "config_panel_domain": const.DOMAIN,
        "handle_safe_area": True,
    }


async def test_editor_panel_is_registered(
    hass: HomeAssistant, setup_habi: bool
) -> None:
    """The editor is an admin-only custom panel serving the built bundle."""
    panel = hass.data[frontend.DATA_PANELS][const.EDITOR_PANEL_URL_PATH]
    assert panel.component_name == "custom"
    assert panel.require_admin is True
    assert panel.config_panel_domain == const.DOMAIN
    assert panel.sidebar_title == "Panel layout"
    assert panel.config is not None
    custom = panel.config["_panel_custom"]
    assert custom["name"] == const.EDITOR_ELEMENT
    assert custom["module_url"].startswith(
        f"{const.EDITOR_STATIC_URL}/{const.EDITOR_MODULE}?v="
    )
    assert (editor.STATIC_DIR / const.EDITOR_MODULE).is_file()


async def test_registry_command_returns_editor_contract(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    """The editor reads components, subjects, and caps over the WS API."""
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": const.WS_TYPE_REGISTRY_GET})
    result = (await client.receive_json())["result"]

    assert result["registry_version"] == load_registry().version
    names = {component["name"] for component in result["components"]}
    assert {"main_light_card", "context_header"} <= names
    subjects = {subject["name"]: subject["type"] for subject in result["subjects"]}
    assert subjects["brightness"] == "int"
    assert subjects["room_name"] == "string"
    assert result["limits"] == {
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
    }


async def test_panels_command_tracks_stored_layout(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    """The panel list carries live state plus whether HA has a document."""
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": const.WS_TYPE_LAYOUT_PANELS})
    result = (await client.receive_json())["result"]
    entry = result["entries"][0]

    assert entry["entry_id"] == paired_panel.entry_id
    assert entry["device_id"] == paired_panel.data[const.CONF_DEVICE_ID]
    assert entry["connected"] is False
    assert entry["applied_revision"] is None
    assert entry["has_layout"] is False
    assert entry["is_reset"] is False

    manager: SessionManager = hass.data[const.DOMAIN]
    await manager.async_save_layout(
        paired_panel, _document(paired_panel.data[const.CONF_DEVICE_ID])
    )

    await client.send_json({"id": 2, "type": const.WS_TYPE_LAYOUT_PANELS})
    entry = (await client.receive_json())["result"]["entries"][0]
    assert entry["has_layout"] is True
    assert entry["is_reset"] is False


async def test_layout_updated_event_fires_on_save_and_reset(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    hass_ws_client,
) -> None:
    """The editor refreshes when HA stores a document or a reset."""
    events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        const.EVENT_LAYOUT_UPDATED, lambda event: events.append(dict(event.data))
    )
    manager: SessionManager = hass.data[const.DOMAIN]
    device_id = paired_panel.data[const.CONF_DEVICE_ID]

    await manager.async_save_layout(paired_panel, _document(device_id))
    await manager.async_reset_layout(paired_panel)
    await hass.async_block_till_done()

    assert events == [
        {"entry_id": paired_panel.entry_id},
        {"entry_id": paired_panel.entry_id},
    ]


async def test_editor_static_bundle_is_served(
    hass: HomeAssistant, setup_habi: bool, hass_client
) -> None:
    """The module URL resolves to the shipped JS bundle."""
    client = await hass_client()
    response = await client.get(f"{const.EDITOR_STATIC_URL}/{const.EDITOR_MODULE}")
    assert response.status == 200
    body = await response.text()
    assert "habi-panel-editor" in body


async def test_reset_marks_the_panel_without_a_document(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    """A reset is visible to the editor as an explicit (not missing) state."""
    manager: SessionManager = hass.data[const.DOMAIN]
    device_id = paired_panel.data[const.CONF_DEVICE_ID]
    await manager.async_save_layout(paired_panel, _document(device_id))
    await manager.async_reset_layout(paired_panel)

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": const.WS_TYPE_LAYOUT_PANELS})
    entry = (await client.receive_json())["result"]["entries"][0]
    assert entry["has_layout"] is False
    assert entry["is_reset"] is True
