"""HTTP client for the standalone demo notification/time services.

The panel keeps its single Home Assistant WebSocket session; this module
polls the two demo services and the session manager forwards compact
snapshots to the panel. The services are deliberately independent of Home
Assistant (see ``demo_services/``), so their URLs are configurable per
panel and default to loopback.

A failed request returns ``None``; the caller keeps the last known
snapshot rather than clearing the panel's icons just because a demo
service is briefly unreachable.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

REQUEST_TIMEOUT = 2.0

_LOGGER = logging.getLogger(__name__)
MAX_ITEMS = 3
MAX_TITLE = 80
MAX_MESSAGE = 300
MAX_NAME = 40
MAX_TEXT = 160


def base_url(value: str | None, default: str) -> str:
    """The configured service root, without a trailing slash."""
    return (value or default).strip().rstrip("/")


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


async def _request(
    hass: HomeAssistant,
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
) -> Any | None:
    """One short JSON request; ``None`` means the service did not answer."""
    session = async_get_clientsession(hass)
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            async with session.request(method, url, json=payload) as response:
                if response.status >= 400:
                    return None
                if response.content_type != "application/json":
                    return None
                return await response.json()
    except (TimeoutError, ClientError, ValueError) as err:
        _LOGGER.warning("Demo service %s %s failed: %s", method, url, err)
        return None


async def fetch_notifications(
    hass: HomeAssistant, url: str
) -> list[dict[str, str]] | None:
    """Read the notification list, ready for the panel's three rows."""
    data = await _request(hass, "GET", f"{url}/notifications")
    if not isinstance(data, dict):
        return None
    items = data.get("notifications")
    if not isinstance(items, list):
        return None
    result: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        notification_id = _text(item.get("id"), MAX_TEXT)
        title = _text(item.get("title"), MAX_TITLE)
        message = _text(item.get("message"), MAX_MESSAGE)
        if not notification_id or not (title or message):
            continue
        result.append({"id": notification_id, "title": title, "message": message})
        if len(result) >= MAX_ITEMS:
            break
    return result


async def fetch_timers(hass: HomeAssistant, url: str) -> list[dict[str, Any]] | None:
    """Read active timers, nearest first, ready for the panel's three rows."""
    data = await _request(hass, "GET", f"{url}/timers")
    if not isinstance(data, dict):
        return None
    items = data.get("timers")
    if not isinstance(items, list):
        return None
    result: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        timer_id = _text(item.get("id"), MAX_TEXT)
        name = _text(item.get("name"), MAX_NAME) or "Timer"
        remaining = item.get("remaining_seconds")
        if (
            not timer_id
            or isinstance(remaining, bool)
            or not isinstance(remaining, (int, float))
        ):
            continue
        seconds = max(0, int(remaining))
        if seconds == 0:
            continue
        result.append({"id": timer_id, "name": name, "remaining": seconds})
    result.sort(key=lambda item: item["remaining"])
    return result[:MAX_ITEMS]


async def dismiss_notification(
    hass: HomeAssistant, url: str, notification_id: str
) -> bool:
    """Dismiss one notification in the service."""
    return (
        await _request(hass, "DELETE", f"{url}/notifications/{notification_id}")
        is not None
    )


async def clear_notifications(hass: HomeAssistant, url: str) -> bool:
    """Clear every notification in the service."""
    return await _request(hass, "DELETE", f"{url}/notifications") is not None


async def start_timer(
    hass: HomeAssistant,
    url: str,
    *,
    name: str = "Timer",
    seconds: int,
) -> bool:
    """Add a timer to the service."""
    return (
        await _request(
            hass,
            "POST",
            f"{url}/timers",
            {"name": name, "duration": seconds},
        )
        is not None
    )


async def cancel_timer(hass: HomeAssistant, url: str, timer_id: str) -> bool:
    """Cancel one timer in the service."""
    return await _request(hass, "DELETE", f"{url}/timers/{timer_id}") is not None


async def clear_timers(hass: HomeAssistant, url: str) -> bool:
    """Cancel every timer in the service."""
    return await _request(hass, "DELETE", f"{url}/timers") is not None
