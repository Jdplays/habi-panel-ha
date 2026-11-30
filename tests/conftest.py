"""Shared fixtures for the habi_panel test suite.

Discovery: Home Assistant's loader imports a top-level
``custom_components`` package after temporarily mounting the config
directory onto ``sys.path`` (``loader._async_mount_config_dir``). The
repo root is put on ``sys.path`` below and ``custom_components`` is a
regular package (see its ``__init__.py``), so the integration is always
found — and only it.

The ``hass_config_dir`` override uses a bare temp directory instead of
the plugin's ``hass_tmp_config_dir`` (which copies the plugin's own
``testing_config``, including *its* ``custom_components`` regular
package, which would shadow this repo's during the import race).
"""

import sys
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from homeassistant.config_entries import ConfigEntryState  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    MockConfigEntry,
    async_setup_component,
)

from custom_components.habi_panel import const  # noqa: E402
from fake_panel import (  # noqa: E402
    FakePanel,
    PanelIdentity,
    make_panel_connection_factory,
)

# ---------------------------------------------------------------------------
# Environment.
# ---------------------------------------------------------------------------


@pytest.fixture
def hass_config_dir(tmp_path: Path) -> str:
    """A clean per-test config directory (see module docstring)."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    return str(config_dir)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Every test may load the custom integration."""


# ---------------------------------------------------------------------------
# The integration.
# ---------------------------------------------------------------------------


@pytest.fixture
async def setup_habi(hass: HomeAssistant) -> bool:
    """Set up ``websocket_api`` (a dependency) and ``habi_panel``."""
    assert await async_setup_component(hass, "websocket_api", {})
    assert await async_setup_component(hass, const.DOMAIN, {})


@pytest.fixture
def add_paired_panel(
    hass: HomeAssistant, setup_habi: bool
) -> Callable[[PanelIdentity, str], Awaitable[MockConfigEntry]]:
    """``await add(identity, panel_url)`` -> a loaded config entry.

    Its data mirrors what ``pairing.async_pair`` stores: non-sensitive
    ids only. Used directly by ``paired_panel`` and by multi-panel tests.
    """

    async def add(
        identity: PanelIdentity, panel_url: str = "http://192.168.1.42"
    ) -> MockConfigEntry:
        name = f"Panel {identity.device_id[:8]}"
        entry = MockConfigEntry(
            domain=const.DOMAIN,
            title=name,
            unique_id=identity.device_id,
            data={
                const.CONF_DEVICE_ID: identity.device_id,
                const.CONF_NAME: name,
                const.CONF_PANEL_URL: panel_url,
                const.CONF_HA_URL: "http://192.168.1.10:8123",
                const.CONF_USER_ID: identity.user_id,
                const.CONF_REFRESH_TOKEN_ID: identity.refresh_token_id,
            },
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        return entry

    return add


@pytest.fixture
async def paired_panel(
    fake_panel: FakePanel,
    panel_identity: PanelIdentity,
    add_paired_panel: Callable[[PanelIdentity, str], Awaitable[MockConfigEntry]],
) -> MockConfigEntry:
    """A fully paired panel: credentials + config entry + integration up."""
    return await add_paired_panel(panel_identity, fake_panel.url)


# ---------------------------------------------------------------------------
# The panel side.
# ---------------------------------------------------------------------------


@pytest.fixture
async def fake_panel(
    aiohttp_client: Any, socket_enabled: None
) -> AsyncGenerator[FakePanel]:
    """The panel's onboarding listener on a real (loopback) test server.

    ``socket_enabled`` (a pytest-socket fixture) unblocks the real TCP
    socket the listener binds; the plugin otherwise disables all
    non-Unix sockets for every test.
    """
    panel = FakePanel()
    client = await aiohttp_client(panel.app)
    panel.url = f"http://{client.host}:{client.port}"
    yield panel


@pytest.fixture
def panel_identity_factory(
    hass: HomeAssistant,
) -> Callable[[], Awaitable[PanelIdentity]]:
    """Mint panel identities on demand (multi-panel tests use this too).

    Mirrors the credential parameters of
    ``pairing.async_create_panel_credentials`` so session tests talk to
    the WS API exactly as a real paired panel would.
    """

    async def create() -> PanelIdentity:
        device_id = str(uuid.uuid4())
        name = f"habi-panel-{device_id[:8]}"
        user = await hass.auth.async_create_system_user(name)
        refresh_token = await hass.auth.async_create_refresh_token(
            user,
            client_name=name,
            access_token_expiration=timedelta(days=const.ACCESS_TOKEN_TTL_DAYS),
        )
        access_token = hass.auth.async_create_access_token(refresh_token)
        return PanelIdentity(
            device_id=device_id,
            user_id=user.id,
            refresh_token_id=refresh_token.id,
            access_token=access_token,
        )

    return create


@pytest.fixture
async def panel_identity(
    panel_identity_factory: Callable[[], Awaitable[PanelIdentity]],
) -> PanelIdentity:
    return await panel_identity_factory()


@pytest.fixture
def connect_panel(aiohttp_client: Any, socket_enabled: None) -> Any:
    """``await connect_panel(app, access_token)`` -> a ``PanelConnection``.

    Opens a raw WS on ``app`` (usually ``hass.http.app``) and runs the
    protocol ``auth`` handshake; pass ``access_token=None`` for an
    unauthenticated connection.
    """
    return make_panel_connection_factory(aiohttp_client)
