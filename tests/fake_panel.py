"""A fake Habi panel for tests.

Two stand-ins, one per surface the panel exposes:

* :class:`FakePanel` — the onboarding HTTP listener (the ``/pair`` and
  ``/pair/token`` POST endpoints from the firmware contract). Tests point
  the config flow's ``panel_url`` at it; it records every call so tests
  can assert exactly what the integration sent, and its responses are
  mutable so each error path can be exercised.

* :class:`PanelConnection` — a raw client for HA's WebSocket API playing
  the *panel* side of the session protocol: the ``auth`` handshake, then
  ``hello`` / ``status``. Raw on purpose: tests must see exactly what the
  WS API sends, including error messages and closes.

* :class:`PanelIdentity` — the result of minting a panel's credentials
  (system user + system refresh token + its access-token JWT); what the
  ``panel_identity`` fixture stands in for a successfully paired panel.
"""

import asyncio
import itertools
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientWebSocketResponse, WSMsgType, web

from custom_components.habi_panel import const


@dataclass(frozen=True)
class PairingCall:
    """One pairing HTTP call received by the fake panel."""

    path: str
    payload: dict[str, Any]


class FakePanel:
    """The panel's one-time onboarding HTTP listener."""

    def __init__(self, device_id: str | None = None) -> None:
        self.device_id = device_id or str(uuid.uuid4())
        self.app = web.Application()
        self.calls: list[PairingCall] = []
        # What each endpoint answers: (http status, json body). The
        # defaults are the success responses; tests overwrite them to
        # exercise the error paths (see const.PANEL_ERR_*).
        self.challenge_id = "0123456789abcdef"
        self.pin = "482193"
        self.start_response: tuple[int, dict[str, Any]] = (
            200,
            {"challenge_id": self.challenge_id, "expires_in": 300},
        )
        self.confirm_response: tuple[int, dict[str, Any]] = (
            200,
            {
                "device_id": self.device_id,
                "name": "habi-panel-test",
                "capabilities": {"relays": 2},
            },
        )
        self.token_response: tuple[int, dict[str, Any]] = (200, {"ok": True})
        self.app.router.add_post(const.PAIR_START_ENDPOINT, self._handle_start)
        self.app.router.add_post(const.PAIR_CONFIRM_ENDPOINT, self._handle_confirm)
        self.app.router.add_post(const.PAIR_TOKEN_ENDPOINT, self._handle_token)

    async def _handle_start(self, request: web.Request) -> web.Response:
        payload = await request.json()
        self.calls.append(PairingCall(const.PAIR_START_ENDPOINT, payload))
        status, body = self.start_response
        return web.json_response(body, status=status)

    async def _handle_confirm(self, request: web.Request) -> web.Response:
        payload = await request.json()
        self.calls.append(PairingCall(const.PAIR_CONFIRM_ENDPOINT, payload))
        status, body = self.confirm_response
        return web.json_response(body, status=status)

    async def _handle_token(self, request: web.Request) -> web.Response:
        payload = await request.json()
        self.calls.append(PairingCall(const.PAIR_TOKEN_ENDPOINT, payload))
        status, body = self.token_response
        return web.json_response(body, status=status)


@dataclass
class PanelIdentity:
    """A paired panel's identity, as it lives in HA's auth store.

    Mirrors what ``pairing.async_create_panel_credentials`` produces;
    the ``access_token`` is the opaque JWT the panel would store.
    """

    device_id: str
    user_id: str
    refresh_token_id: str
    access_token: str


class PanelConnection:
    """A raw panel-side client of HA's WebSocket API.

    ``auth(access_token)`` performs the protocol handshake; pass
    ``None`` to stop after ``auth_required`` (an unauthenticated
    connection). ``send`` returns the response message for the command
    or ``None`` if the socket closed first — tests asserting an error
    reply before a forced close must accept both outcomes, because the
    close can beat the reply out of the door.
    """

    def __init__(self, ws: ClientWebSocketResponse) -> None:
        self._ws = ws
        self._ids = itertools.count(1)
        self.last_auth_response: dict[str, Any] | None = None

    async def auth(
        self, access_token: str | None, *, expect_ok: bool = True
    ) -> dict[str, Any]:
        """Do the protocol ``auth`` handshake (or stop, if ``None``).

        With ``expect_ok=False`` the handshake is not asserted, so the
        caller can inspect ``last_auth_response`` (e.g. ``auth_invalid``
        for a revoked token).
        """
        resp = await self.next_message()
        assert resp is not None, "socket closed before auth_required"
        assert resp["type"] == "auth_required", resp
        if access_token is None:
            self.last_auth_response = resp
            return resp
        await self._ws.send_json({"type": "auth", "access_token": access_token})
        ok = await self.next_message()
        assert ok is not None, "socket closed during auth"
        self.last_auth_response = ok
        if expect_ok:
            assert ok["type"] == "auth_ok", ok
        return ok

    async def close(self) -> None:
        """Close the client side of the socket (idempotent)."""
        if not self._ws.closed:
            await self._ws.close()

    async def next_raw_message(self, timeout: float = 2.0) -> str | None:
        """The next raw text frame, or ``None`` if the connection closed.

        Fails the test if no message (and no close) arrives in time.
        Checksum tests need the exact bytes HA put on the wire.
        """
        try:
            msg = await asyncio.wait_for(self._ws.receive(), timeout)
        except TimeoutError:
            raise AssertionError("timed out waiting for a panel message") from None
        if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED):
            return None
        if msg.type is not WSMsgType.TEXT:
            raise AssertionError(f"unexpected non-text WS message: {msg}")
        return msg.data

    async def next_message(self, timeout: float = 2.0) -> dict[str, Any] | None:
        """The next message, or ``None`` if the connection closed first."""
        raw = await self.next_raw_message(timeout)
        return None if raw is None else json.loads(raw)

    async def next_message_or_none(self, timeout: float = 0.2) -> dict[str, Any] | None:
        """The next message, ``None`` on close, or ``None`` on timeout."""
        try:
            return await self.next_message(timeout)
        except AssertionError:
            return None

    async def next_message_of_type(
        self, msg_type: str, timeout: float = 2.0
    ) -> dict[str, Any] | None:
        """Consume messages until one of ``msg_type`` arrives."""
        while True:
            message = await self.next_message(timeout)
            if message is None or message.get("type") == msg_type:
                return message

    async def send(self, msg_type: str, **params: Any) -> dict[str, Any] | None:
        """Send a command; its response, or ``None`` if closed first."""
        msg_id = next(self._ids)
        await self._ws.send_json({"id": msg_id, "type": msg_type, **params})
        while True:
            resp = await self.next_message()
            if resp is None:
                return None
            if resp.get("id") == msg_id:
                return resp
            # Otherwise: an unsolicited message (e.g. an event); keep
            # waiting for the response to this command.

    async def wait_for_close(self, timeout: float = 2.0) -> bool:
        """Consume messages until the socket closes.

        Returns ``True`` if it closed, ``False`` on timeout.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            if await self.next_message(timeout=remaining) is None:
                return True


def make_panel_connection_factory(
    aiohttp_client: Callable[[Any], Any],
) -> Callable[[web.Application, str | None], Awaitable[PanelConnection]]:
    """Build an ``await connect(app, access_token)`` helper.

    Opens a raw WS on ``app`` (usually ``hass.http.app``) and runs the
    protocol ``auth`` handshake with ``access_token``; ``None`` leaves
    the connection unauthenticated (stopped at ``auth_required``).
    """

    async def connect(
        app: web.Application,
        access_token: str | None = None,
        *,
        expect_ok: bool = True,
    ) -> PanelConnection:
        client = await aiohttp_client(app)
        ws = await client.ws_connect("/api/websocket")
        conn = PanelConnection(ws)
        await conn.auth(access_token, expect_ok=expect_ok)
        return conn

    return connect


__all__ = [
    "FakePanel",
    "PairingCall",
    "PanelConnection",
    "PanelIdentity",
    "make_panel_connection_factory",
]
