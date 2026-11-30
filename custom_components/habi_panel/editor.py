"""Register the WYSIWYG layout editor as a Home Assistant frontend panel.

The editor is a small React application built from ``frontend/`` and
shipped as a pre-built module under ``static/``. It runs inside Home
Assistant as a custom panel (``panel_custom``), is admin-only, and talks
to the integration exclusively through the admin WebSocket commands in
:mod:`layout_api`.

The panel is registered once per Home Assistant instance from
``async_setup``. Reloading a config entry does not touch it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from . import const

_LOGGER = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


async def async_setup_editor(hass: HomeAssistant) -> None:
    """Serve the editor bundle and add it to the sidebar."""
    if frontend.async_panel_exists(hass, const.EDITOR_PANEL_URL_PATH):
        return

    if not (STATIC_DIR / const.EDITOR_MODULE).is_file():
        _LOGGER.error(
            "The Habi Panel editor bundle is missing (%s); "
            "build frontend/ and commit custom_components/habi_panel/static/",
            STATIC_DIR / const.EDITOR_MODULE,
        )
        return

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                const.EDITOR_STATIC_URL,
                str(STATIC_DIR),
                cache_headers=False,
            )
        ]
    )

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=const.EDITOR_PANEL_URL_PATH,
        webcomponent_name=const.EDITOR_ELEMENT,
        sidebar_title="Panel layout",
        sidebar_icon="mdi:view-dashboard-edit",
        module_url=f"{const.EDITOR_STATIC_URL}/{const.EDITOR_MODULE}",
        config={"domain": const.DOMAIN},
        require_admin=True,
        config_panel_domain=const.DOMAIN,
        handle_safe_area=True,
    )
