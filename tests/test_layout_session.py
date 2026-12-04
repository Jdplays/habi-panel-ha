"""Layout delivery: bootstrap on connect, save/reset, services, WS API."""

from __future__ import annotations

import json
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.habi_panel import const, layout
from custom_components.habi_panel.session import SessionManager


def _document(device_id: str) -> dict[str, Any]:
    """A valid document using only today's placeable components."""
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


def _manager(hass: HomeAssistant) -> SessionManager:
    return hass.data[const.DOMAIN]


async def _hello(conn, device_id: str, **kwargs: Any) -> dict[str, Any] | None:
    return await conn.send(const.TYPE_HELLO, device=device_id, **kwargs)


async def test_hello_without_layout_sends_no_bootstrap(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """HA has no document yet: the panel keeps its compiled-in UI."""
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    assert (await conn.next_message())["type"] == const.TYPE_HEADER
    assert await conn.next_message_or_none(0.1) is None
    await conn.close()


async def test_header_clock_timer_pushes_with_the_interval_argument(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """The minute timer passes the current time, so the push must accept it.

    ``async_track_time_interval`` calls its callback with a ``now`` argument;
    a two-argument ``_send_header`` raised ``TypeError`` and the panel clock
    only advanced when some header entity happened to change.
    """
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    assert (await conn.next_message())["type"] == const.TYPE_HEADER

    _manager(hass)._send_header(paired_panel, dt_util.utcnow())

    header = await conn.next_message_of_type(const.TYPE_HEADER)
    assert header is not None
    assert header["type"] == const.TYPE_HEADER
    assert header["time"]
    await conn.close()


async def test_hello_sends_stored_layout(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A stored document is bootstrapped after the hello result."""
    saved, pushed = await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    assert pushed is False  # no live session yet
    assert saved["revision"] == 1

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)

    raw = await conn.next_raw_message()
    assert raw is not None
    envelope = json.loads(raw)
    assert envelope["type"] == const.TYPE_BOOTSTRAP
    assert envelope["layout"] == saved
    assert envelope["checksum"] == layout.checksum(saved)
    await conn.close()


async def test_reconnect_rebootstraps(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A reconnect converges on the stored document again."""
    await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )

    first = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(first, panel_identity.device_id)
    assert (await first.next_message())["type"] == const.TYPE_BOOTSTRAP
    await first.close()

    second = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(second, panel_identity.device_id)
    assert (await second.next_message())["type"] == const.TYPE_BOOTSTRAP
    await second.close()


async def test_registry_mismatch_skips_bootstrap(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A panel on another component set gets no document."""
    await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id, registry_version="9.9.9")

    session = _manager(hass).session_for_entry(paired_panel.entry_id)
    assert session is not None
    assert session.registry_version == "9.9.9"
    assert (await conn.next_message())["type"] == const.TYPE_HEADER
    assert await conn.next_message_or_none(0.1) is None
    await conn.close()


async def test_status_records_revision_and_registry(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    await conn.send(
        const.TYPE_STATUS,
        applied_revision=3,
        registry_version="0.1.0",
        health="ok",
    )

    session = _manager(hass).session_for_entry(paired_panel.entry_id)
    assert session is not None
    assert session.status.applied_revision == 3
    assert session.status.registry_version == "0.1.0"
    assert session.registry_version == "0.1.0"

    state = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_GET_LAYOUT,
        {"entry_id": paired_panel.entry_id},
        blocking=True,
        return_response=True,
    )
    assert state["connected"] is True
    assert state["applied_revision"] == 3
    assert state["registry_version"] == "0.1.0"
    await conn.close()


async def test_save_service_assigns_revision_and_pushes(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)

    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_SAVE_LAYOUT,
        {
            "entry_id": paired_panel.entry_id,
            "layout": _document(panel_identity.device_id),
        },
        blocking=True,
        return_response=True,
    )
    assert result["pushed"] is True
    assert result["layout"]["revision"] == 1

    message = await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert message is not None
    assert message["layout"]["revision"] == 1
    assert message["checksum"] == layout.checksum(message["layout"])

    # Saving again bumps the stored revision.
    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_SAVE_LAYOUT,
        {
            "entry_id": paired_panel.entry_id,
            "layout": _document(panel_identity.device_id),
        },
        blocking=True,
        return_response=True,
    )
    assert result["layout"]["revision"] == 2
    message = await conn.next_message_of_type(const.TYPE_BOOTSTRAP)
    assert message is not None
    assert message["layout"]["revision"] == 2
    await conn.close()


async def test_save_service_rejects_invalid_document(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity
) -> None:
    document = _document(panel_identity.device_id)
    document["screens"][0]["instances"] = [{"component": "missing_card"}]

    with pytest.raises(ServiceValidationError, match="unknown component"):
        await hass.services.async_call(
            const.DOMAIN,
            const.SERVICE_SAVE_LAYOUT,
            {"entry_id": paired_panel.entry_id, "layout": document},
            blocking=True,
            return_response=True,
        )

    assert await _manager(hass).async_get_layout(paired_panel) is None


async def test_get_layout_service(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity
) -> None:
    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_GET_LAYOUT,
        {"entry_id": paired_panel.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result["layout"] is None

    saved, _ = await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_GET_LAYOUT,
        {"entry_id": paired_panel.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result["layout"] == saved


async def test_reset_service_pushes_reset_and_forgets(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    assert (await conn.next_message())["type"] == const.TYPE_BOOTSTRAP

    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_RESET_LAYOUT,
        {"entry_id": paired_panel.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result["pushed"] is True
    assert await conn.next_message_of_type(const.TYPE_BOOTSTRAP) == {
        "type": const.TYPE_BOOTSTRAP,
        "layout": None,
    }
    assert await _manager(hass).async_get_layout(paired_panel) is None
    await conn.close()


async def test_reset_while_offline_is_delivered_on_connect(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A reset is remembered and reaches a panel that is offline."""
    await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    result = await hass.services.async_call(
        const.DOMAIN,
        const.SERVICE_RESET_LAYOUT,
        {"entry_id": paired_panel.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result["pushed"] is False

    conn = await connect_panel(hass.http.app, panel_identity.access_token)
    await _hello(conn, panel_identity.device_id)
    assert await conn.next_message() == {
        "type": const.TYPE_BOOTSTRAP,
        "layout": None,
    }
    await conn.close()

    # A save after the reset continues the revision sequence.
    saved, _ = await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    assert saved["revision"] == 2


async def test_save_service_requires_admin(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity
) -> None:
    user = MockUser().add_to_hass(hass)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            const.DOMAIN,
            const.SERVICE_SAVE_LAYOUT,
            {
                "entry_id": paired_panel.entry_id,
                "layout": _document(panel_identity.device_id),
            },
            blocking=True,
            return_response=True,
            context=Context(user_id=user.id),
        )
    assert await _manager(hass).async_get_layout(paired_panel) is None


async def test_removing_the_entry_forgets_the_layout(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity
) -> None:
    await _manager(hass).async_save_layout(
        paired_panel, _document(panel_identity.device_id)
    )
    store = layout.LayoutStore(hass)
    assert await store.async_load(paired_panel.entry_id) is not None

    await hass.config_entries.async_remove(paired_panel.entry_id)
    await hass.async_block_till_done()
    assert await store.async_load(paired_panel.entry_id) is None


async def test_ws_layout_roundtrip(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    entry_id = paired_panel.entry_id

    await client.send_json(
        {"id": 1, "type": const.WS_TYPE_LAYOUT_GET, "entry_id": entry_id}
    )
    first = await client.receive_json()
    assert first["result"]["layout"] is None
    assert first["result"]["connected"] is False
    assert first["result"]["applied_revision"] is None

    await client.send_json(
        {
            "id": 2,
            "type": const.WS_TYPE_LAYOUT_SAVE,
            "entry_id": entry_id,
            "layout": _document(paired_panel.data[const.CONF_DEVICE_ID]),
        }
    )
    saved = await client.receive_json()
    assert saved["success"] is True
    assert saved["result"]["layout"]["revision"] == 1
    assert saved["result"]["pushed"] is False  # no live session

    await client.send_json(
        {"id": 3, "type": const.WS_TYPE_LAYOUT_GET, "entry_id": entry_id}
    )
    got = await client.receive_json()
    assert got["result"]["layout"] == saved["result"]["layout"]

    await client.send_json(
        {"id": 4, "type": const.WS_TYPE_LAYOUT_RESET, "entry_id": entry_id}
    )
    assert (await client.receive_json())["result"] == {"pushed": False}

    await client.send_json(
        {"id": 5, "type": const.WS_TYPE_LAYOUT_GET, "entry_id": entry_id}
    )
    assert (await client.receive_json())["result"]["layout"] is None


async def test_ws_save_rejects_invalid_document(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": const.WS_TYPE_LAYOUT_SAVE,
            "entry_id": paired_panel.entry_id,
            "layout": {"schema_version": 1},
        }
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"


async def test_ws_unknown_entry(
    hass: HomeAssistant, paired_panel: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": const.WS_TYPE_LAYOUT_GET, "entry_id": "missing"}
    )
    response = await client.receive_json()
    assert response["success"] is False
    assert response["error"]["code"] == "not_found"


async def test_save_layout_strips_legacy_footer_and_pinned_chrome(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity
) -> None:
    """The saved/pushed document never carries the removed footer."""
    document = _document(panel_identity.device_id)
    document["chrome"] = {
        "header": {"enabled": True},
        "footer": {"enabled": True, "tabs": []},
    }

    saved, _ = await _manager(hass).async_save_layout(paired_panel, document)

    assert saved["chrome"] == {"header": {"enabled": True}}
    for screen in saved["screens"]:
        assert all(
            instance.get("component") not in {"context_header", "navigation_dock"}
            for instance in screen["instances"]
        )
