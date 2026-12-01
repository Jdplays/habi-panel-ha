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

import inspect
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from . import const

_LOGGER = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


def panel_options(parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Only pass panel arguments this Home Assistant version understands.

    ``config_panel_domain`` and ``handle_safe_area`` were added over time;
    an older core rejects the whole setup with a ``TypeError`` otherwise.
    """
    options: dict[str, Any] = {}
    if "config_panel_domain" in parameters:
        options["config_panel_domain"] = const.DOMAIN
    if "handle_safe_area" in parameters:
        options["handle_safe_area"] = True
    return options


def _panel_exists(hass: HomeAssistant) -> bool:
    """Whether the editor panel is already registered."""
    checker = getattr(frontend, "async_panel_exists", None)
    if checker is not None:
        return checker(hass, const.EDITOR_PANEL_URL_PATH)
    panels = hass.data.get(getattr(frontend, "DATA_PANELS", "frontend_panels"), {})
    return const.EDITOR_PANEL_URL_PATH in panels


async def async_setup_editor(hass: HomeAssistant) -> None:
    """Serve the editor bundle and add it to the sidebar."""
    if _panel_exists(hass):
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

    integration = await async_get_integration(hass, const.DOMAIN)
    # The module URL changes with every release so an upgraded browser
    # cannot keep serving the previous editor from its cache.
    module_url = (
        f"{const.EDITOR_STATIC_URL}/{const.EDITOR_MODULE}"
        f"?v={integration.version or 'dev'}"
    )
    parameters = inspect.signature(panel_custom.async_register_panel).parameters
    result = panel_custom.async_register_panel(
        hass,
        frontend_url_path=const.EDITOR_PANEL_URL_PATH,
        webcomponent_name=const.EDITOR_ELEMENT,
        sidebar_title="Panel layout",
        sidebar_icon="mdi:view-dashboard-edit",
        module_url=module_url,
        config={"domain": const.DOMAIN},
        require_admin=True,
        **panel_options(parameters),
    )
    if inspect.isawaitable(result):
        await result
