"""Tests for the per-panel WebSocket session (``session.py``).

The panel side is a raw WS client (``PanelConnection``): these tests
assert the exact wire behaviour the firmware relies on — result and
error messages, and which closes happen.

Envelope note (HA 2026.10): a command answer is always
``{"id": ..., "type": "result", ...}``; success carries
``"success": true, "result": ...``, failure carries
``"success": false, "error": {"code": ..., "message": ...}``. There is
no longer a ``{"type": "error"}`` message.
"""

import uuid

import pytest
from homeassistant.components.websocket_api.const import (
    ERR_INVALID_FORMAT,
    ERR_UNAUTHORIZED,
    ERR_UNKNOWN_COMMAND,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.habi_panel import const
from custom_components.habi_panel.session import SessionManager


async def _connect(hass: HomeAssistant, connect_panel, token: str | None, **kwargs):
    return await connect_panel(hass.http.app, token, **kwargs)


async def _hello(conn, device_id: str) -> dict | None:
    return await conn.send(const.TYPE_HELLO, device=device_id)


def _assert_ok(resp: dict | None, code: str) -> None:
    """``resp`` is the successful answer to ``code``'s request."""
    assert resp is not None, "socket closed before the response"
    assert resp["type"] == "result", resp
    assert resp["success"] is True, resp


async def test_hello_success(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity, connect_panel
) -> None:
    """A correct hello establishes the session and answers with HA's version."""
    manager: SessionManager = hass.data[const.DOMAIN]
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    resp = await _hello(conn, panel_identity.device_id)

    _assert_ok(resp, const.TYPE_HELLO)
    assert resp["result"]["ha_version"] == HA_VERSION

    session = manager.session_for_entry(paired_panel.entry_id)
    assert session is not None
    assert session.device_id == panel_identity.device_id
    assert session.connection is not None
    # The session belongs to the panel's system user.
    assert session.connection.user.id == panel_identity.user_id
    assert session.connected_at is not None

    await conn.close()


async def test_hello_repeated_is_idempotent(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    manager: SessionManager = hass.data[const.DOMAIN]
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)
    # Re-hello (e.g. the firmware's reconnect logic) is not an error.
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)
    assert manager.session_for_entry(paired_panel.entry_id) is not None
    await conn.close()


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_hello_unauthenticated(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    connect_panel,
) -> None:
    """A command before the auth handshake drops the connection.

    HA's WS API mandates the protocol ``auth`` phase: a command that
    arrives during it is rejected (an ``auth_invalid`` that the close
    can beat out of the door) and the socket is closed. The panel
    always authenticates first, so this is a defensive path — the
    observable contract is simply: no command answer, connection gone.

    ``expected_lingering_timers``: the close-during-auth path races
    inside aiohttp (3.14.5) — the peer's close frame re-enters the
    already-closed ``WebSocketResponse`` and ``_reset_heartbeat``
    reschedules a ``_send_heartbeat`` timer on it (it never checks the
    closed flag). The lingering timer is framework-internal; there is
    nothing this integration schedules. Remove the mark once upstream
    fixes it.
    """
    conn = await _connect(hass, connect_panel, None)
    resp = await _hello(conn, uuid.uuid4().hex)
    assert resp is None
    assert await conn.wait_for_close()


async def test_hello_non_system_user(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    connect_panel,
) -> None:
    """Ordinary (non-system) users cannot reach the panel commands."""
    user = MockUser().add_to_hass(hass)
    # A normal user's refresh token is bound to a client (HA enforces
    # this; the client id is a string field, no client record needed).
    refresh_token = await hass.auth.async_create_refresh_token(
        user, client_id="https://example.com/a-human"
    )
    token = hass.auth.async_create_access_token(refresh_token)

    conn = await _connect(hass, connect_panel, token)
    resp = await _hello(conn, paired_panel.data[const.CONF_DEVICE_ID])
    assert resp is not None
    assert resp["type"] == "result", resp
    assert resp["success"] is False, resp
    assert resp["error"]["code"] == "only_system_user"
    await conn.close()


async def test_hello_system_user_without_pairing(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    connect_panel,
) -> None:
    """A system user that was never paired has no session to speak to."""
    user = await hass.auth.async_create_system_user("stray panel")
    refresh_token = await hass.auth.async_create_refresh_token(
        user, client_name="stray panel"
    )
    token = hass.auth.async_create_access_token(refresh_token)

    conn = await _connect(hass, connect_panel, token)
    resp = await _hello(conn, str(uuid.uuid4()))
    assert resp is not None
    assert resp["type"] == "result", resp
    assert resp["success"] is False, resp
    assert resp["error"]["code"] == ERR_UNAUTHORIZED
    await conn.close()


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_hello_identity_mismatch_revokes_and_closes(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """Claiming a device id that is not ours: reject, revoke, close.

    The error reply is queued but the forced close can beat it out of
    the door, so both outcomes are acceptable here.
    """
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    resp = await _hello(conn, str(uuid.uuid4()))
    if resp is not None:
        assert resp["type"] == "result", resp
        assert resp["success"] is False, resp
        assert resp["error"]["code"] == const.ERR_IDENTITY_MISMATCH
    assert await conn.wait_for_close()

    # The refresh token and the user are gone: the JWT no longer validates.
    assert hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is None
    assert await hass.auth.async_get_user(panel_identity.user_id) is None
    conn2 = await _connect(
        hass, connect_panel, panel_identity.access_token, expect_ok=False
    )
    assert conn2.last_auth_response["type"] == "auth_invalid"
    await conn2.close()


async def test_hello_missing_device_is_invalid_format(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    resp = await conn.send(const.TYPE_HELLO)
    assert resp is not None
    assert resp["type"] == "result", resp
    assert resp["success"] is False, resp
    assert resp["error"]["code"] == ERR_INVALID_FORMAT
    await conn.close()


async def test_unknown_command(
    hass: HomeAssistant, paired_panel: MockConfigEntry, panel_identity, connect_panel
) -> None:
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    resp = await conn.send("habi_panel/does_not_exist")
    assert resp is not None
    assert resp["type"] == "result", resp
    assert resp["success"] is False, resp
    assert resp["error"]["code"] == ERR_UNKNOWN_COMMAND
    await conn.close()


async def test_status_before_hello_is_protocol_order(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    resp = await conn.send(const.TYPE_STATUS, health="ok")
    assert resp is not None
    assert resp["type"] == "result", resp
    assert resp["success"] is False, resp
    assert resp["error"]["code"] == const.ERR_PROTOCOL_ORDER
    await conn.close()


async def test_status_reports_merge_partially(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A partial status updates only the fields it carries."""
    manager: SessionManager = hass.data[const.DOMAIN]
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)

    _assert_ok(
        await conn.send(const.TYPE_STATUS, applied_revision=7, health="ok"),
        const.TYPE_STATUS,
    )
    _assert_ok(await conn.send(const.TYPE_STATUS, health="degraded"), const.TYPE_STATUS)

    session = manager.session_for_entry(paired_panel.entry_id)
    assert session is not None
    assert session.status.applied_revision == 7  # retained from the first report
    assert session.status.health == "degraded"  # updated by the partial one
    await conn.close()


async def test_reconnect_replaces_the_session(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """A second connection takes over; the first connection's close must
    not drop the replacement."""
    manager: SessionManager = hass.data[const.DOMAIN]
    first = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(first, panel_identity.device_id), const.TYPE_HELLO)

    second = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(second, panel_identity.device_id), const.TYPE_HELLO)

    await first.close()
    await hass.async_block_till_done()

    # The session still exists and now belongs to the second connection:
    # a status from it succeeds (a status would get protocol_order if the
    # session were still bound to the dead first connection).
    _assert_ok(await second.send(const.TYPE_STATUS, health="ok"), const.TYPE_STATUS)

    await second.close()
    await hass.async_block_till_done()
    assert manager.session_for_entry(paired_panel.entry_id) is None


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_panel_can_remove_its_own_pairing(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)
    response = await conn.send(const.TYPE_UNPAIR)
    # Credential revocation closes the socket; the close can overtake the
    # queued success result, just as it can on identity-mismatch revocation.
    if response is not None:
        _assert_ok(response, const.TYPE_UNPAIR)
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(const.DOMAIN)
    assert hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is None
    assert await conn.wait_for_close()


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_unloading_keeps_the_pairing(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """Unload/reload is routine and must not revoke the panel's credentials."""
    manager: SessionManager = hass.data[const.DOMAIN]
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)

    assert await hass.config_entries.async_unload(paired_panel.entry_id)
    await hass.async_block_till_done()

    # Credentials and the live session survive an unload.
    assert (
        hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is not None
    )
    assert await hass.auth.async_get_user(panel_identity.user_id) is not None
    assert manager.session_for_entry(paired_panel.entry_id) is not None

    # And a reload leaves the panel usable without re-pairing.
    assert await hass.config_entries.async_setup(paired_panel.entry_id)
    await hass.async_block_till_done()
    _assert_ok(await conn.send(const.TYPE_STATUS, health="ok"), const.TYPE_STATUS)
    await conn.close()


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_removing_the_pairing_revokes_credentials(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    connect_panel,
) -> None:
    """Deleting the config entry (not unloading it) kills the token."""
    manager: SessionManager = hass.data[const.DOMAIN]
    conn = await _connect(hass, connect_panel, panel_identity.access_token)
    _assert_ok(await _hello(conn, panel_identity.device_id), const.TYPE_HELLO)

    await hass.config_entries.async_remove(paired_panel.entry_id)
    await hass.async_block_till_done()

    assert manager.session_for_entry(paired_panel.entry_id) is None
    # The refresh token and the system user are gone.
    assert hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is None
    assert await hass.auth.async_get_user(panel_identity.user_id) is None
    # And the live socket was cancelled by the revocation callback.
    assert await conn.wait_for_close()


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_two_panels_are_isolated(
    hass: HomeAssistant,
    paired_panel: MockConfigEntry,
    panel_identity,
    panel_identity_factory,
    add_paired_panel,
    connect_panel,
) -> None:
    """Sessions are per entry: unpairing one panel cannot touch the other."""
    manager: SessionManager = hass.data[const.DOMAIN]
    second = await panel_identity_factory()
    second_entry = await add_paired_panel(second, "http://192.168.1.43")

    first_conn = await _connect(hass, connect_panel, panel_identity.access_token)
    second_conn = await _connect(hass, connect_panel, second.access_token)
    _assert_ok(await _hello(first_conn, panel_identity.device_id), const.TYPE_HELLO)
    _assert_ok(await _hello(second_conn, second.device_id), const.TYPE_HELLO)

    first_session = manager.session_for_entry(paired_panel.entry_id)
    second_session = manager.session_for_entry(second_entry.entry_id)
    assert (
        first_session is not None
        and first_session.device_id == panel_identity.device_id
    )
    assert second_session is not None and second_session.device_id == second.device_id

    response = await first_conn.send(const.TYPE_UNPAIR)
    if response is not None:
        _assert_ok(response, const.TYPE_UNPAIR)
    await hass.async_block_till_done()

    # Only the first pairing is gone; the second panel is unaffected.
    entries = hass.config_entries.async_entries(const.DOMAIN)
    assert [entry.entry_id for entry in entries] == [second_entry.entry_id]
    assert hass.auth.async_get_refresh_token(panel_identity.refresh_token_id) is None
    assert hass.auth.async_get_refresh_token(second.refresh_token_id) is not None
    _assert_ok(
        await second_conn.send(const.TYPE_STATUS, health="ok"), const.TYPE_STATUS
    )

    await second_conn.close()
