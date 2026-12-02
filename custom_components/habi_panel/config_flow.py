"""Discovery-first config flow for a Habi Panel."""

from __future__ import annotations

from typing import Any, override
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from . import const, pairing

_ERR_UNKNOWN = "unknown"

_PAIRING_ERRORS: dict[type[pairing.PairingError], str] = {
    pairing.AlreadyPaired: "already_paired",
    pairing.PinInvalid: "invalid_pin",
    pairing.ChallengeExpired: "challenge_expired",
    pairing.TooManyAttempts: "too_many_attempts",
    pairing.PanelUnreachable: "panel_unreachable",
    pairing.TokenDeliveryFailed: "token_delivery_failed",
    pairing.PanelStorageFailed: "storage_failed",
}

# Errors that mean the current challenge can never succeed; the flow
# asks the panel for a fresh PIN instead of showing the dead one again.
_CHALLENGE_ENDED = (
    pairing.ChallengeExpired,
    pairing.TooManyAttempts,
    pairing.TokenDeliveryFailed,
    pairing.PanelStorageFailed,
)


def _error_key(err: pairing.PairingError) -> str:
    """Map a pairing exception onto its config-flow error key."""
    return next(
        (
            key
            for error_type, key in _PAIRING_ERRORS.items()
            if isinstance(err, error_type)
        ),
        _ERR_UNKNOWN,
    )


def _normalise_url(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = f"http://{value}"
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or parts.hostname is None:
        raise ValueError
    if parts.username is not None or parts.password is not None:
        raise ValueError
    try:
        _ = parts.port
    except ValueError:
        raise ValueError from None
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError
    return value.rstrip("/")


def _default_ha_url(flow: ConfigFlow) -> str:
    return flow.hass.config.internal_url or flow.hass.config.external_url or ""


class HabiPanelConfigFlow(ConfigFlow, domain=const.DOMAIN):
    """Pair a discovered or manually addressed panel."""

    VERSION = 1

    def __init__(self) -> None:
        self._panel_url = ""
        self._name = "Habi Panel"
        self._ha_url = ""
        self._challenge_id = ""
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HabiPanelOptionsFlow:
        """The per-panel demo-service URLs."""
        return HabiPanelOptionsFlow()

    # -- schemas --------------------------------------------------------

    def _connection_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(const.CONF_NAME, default=self._name): cv.string,
                vol.Required(const.CONF_PANEL_URL, default=self._panel_url): cv.string,
                vol.Required(
                    const.CONF_HA_URL, default=self._ha_url or _default_ha_url(self)
                ): cv.string,
            }
        )

    def _ha_url_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(const.CONF_NAME, default=self._name): cv.string,
                vol.Required(
                    const.CONF_HA_URL, default=self._ha_url or _default_ha_url(self)
                ): cv.string,
            }
        )

    def _reauth_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(const.CONF_PANEL_URL, default=self._panel_url): cv.string,
                vol.Required(
                    const.CONF_HA_URL, default=self._ha_url or _default_ha_url(self)
                ): cv.string,
            }
        )

    def _pin_schema(self) -> vol.Schema:
        return vol.Schema({vol.Required("pin"): cv.string})

    # -- helpers --------------------------------------------------------

    async def _start_challenge(
        self,
        *,
        step_id: str,
        data_schema: vol.Schema,
        error: str | None = None,
    ) -> ConfigFlowResult:
        """Ask the panel for a fresh PIN, then show the PIN step.

        ``error`` is shown alongside the fresh PIN prompt (set when the
        previous challenge died and this one replaces it).
        """
        try:
            self._challenge_id = await pairing.async_start_pairing(
                self.hass, self._panel_url
            )
        except pairing.PairingError as err:
            return self.async_show_form(
                step_id=step_id,
                data_schema=data_schema,
                errors={"base": _error_key(err)},
            )
        if error is not None:
            return self.async_show_form(
                step_id="pin", data_schema=self._pin_schema(), errors={"base": error}
            )
        return await self.async_step_pin()

    async def _replace_pairing(
        self, entry: ConfigEntry, new_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Replace an existing entry's credentials with ``new_data``.

        Used when a panel that Home Assistant already has an entry for
        lost its credentials (unpaired on the panel, factory reset, or
        rejected identity) and pairs again: the old token is revoked
        and the entry adopts the freshly minted ones.
        """
        await pairing.async_revoke_credentials(self.hass, entry.data)
        manager = self.hass.data.get(const.DOMAIN)
        if manager is not None:
            manager.drop_entry(entry)
        return self.async_update_reload_and_abort(
            entry,
            unique_id=new_data[const.CONF_DEVICE_ID],
            title=new_data[const.CONF_NAME],
            data=new_data,
        )

    # -- pairing steps --------------------------------------------------

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            self._ha_url = _default_ha_url(self)
            return self.async_show_form(
                step_id="user", data_schema=self._connection_schema()
            )
        try:
            self._panel_url = _normalise_url(user_input[const.CONF_PANEL_URL])
            self._ha_url = _normalise_url(user_input[const.CONF_HA_URL])
        except ValueError:
            return self.async_show_form(
                step_id="user",
                data_schema=self._connection_schema(),
                errors={"base": "invalid_url"},
            )
        self._name = user_input[const.CONF_NAME].strip() or "Habi Panel"
        return await self._start_challenge(
            step_id="user", data_schema=self._connection_schema()
        )

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        host = discovery_info.host
        host_for_url = f"[{host}]" if ":" in host else host
        self._panel_url = f"http://{host_for_url}:{discovery_info.port}"
        self._name = discovery_info.properties.get("name", "Habi Panel")
        self._ha_url = _default_ha_url(self)
        device_id = discovery_info.properties.get("id")
        if device_id:
            existing = await self.async_set_unique_id(device_id)
            if existing is not None:
                # The firmware only advertises over mDNS while it is
                # unpaired, so an already-configured identity means the
                # panel lost its credentials (unpaired on the panel,
                # factory reset, or rejected by us). Re-pair through the
                # reauth flow instead of aborting, which would leave the
                # entry unrecoverable.
                existing.async_start_reauth(
                    self.hass,
                    data={
                        const.CONF_PANEL_URL: self._panel_url,
                        const.CONF_NAME: self._name,
                    },
                )
                return self.async_abort(reason="reauth_started")
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        schema = self._ha_url_schema()
        if user_input is None:
            return self.async_show_form(
                step_id="zeroconf_confirm",
                data_schema=schema,
                description_placeholders={"name": self._name},
            )
        try:
            self._ha_url = _normalise_url(user_input[const.CONF_HA_URL])
        except ValueError:
            return self.async_show_form(
                step_id="zeroconf_confirm",
                data_schema=schema,
                errors={"base": "invalid_url"},
            )
        self._name = user_input[const.CONF_NAME].strip() or self._name
        return await self._start_challenge(
            step_id="zeroconf_confirm", data_schema=schema
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-pair a panel whose credentials are gone.

        Started from discovery when a configured panel re-advertises as
        unpaired; the discovery data supplies its current address.
        """
        self._reauth_entry = self._get_reauth_entry()
        entry_data = entry_data or {}
        entry = self._reauth_entry
        self._panel_url = (
            entry_data.get(const.CONF_PANEL_URL)
            or entry.data.get(const.CONF_PANEL_URL)
            or ""
        )
        self._name = (
            entry_data.get(const.CONF_NAME)
            or entry.data.get(const.CONF_NAME)
            or entry.title
        )
        self._ha_url = (
            entry_data.get(const.CONF_HA_URL)
            or entry.data.get(const.CONF_HA_URL)
            or _default_ha_url(self)
        )
        return await self._start_challenge(
            step_id="reauth_confirm", data_schema=self._reauth_schema()
        )

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        schema = self._reauth_schema()
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=schema,
                description_placeholders={"name": self._name},
            )
        try:
            self._panel_url = _normalise_url(user_input[const.CONF_PANEL_URL])
            self._ha_url = _normalise_url(user_input[const.CONF_HA_URL])
        except ValueError:
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=schema,
                errors={"base": "invalid_url"},
            )
        return await self._start_challenge(step_id="reauth_confirm", data_schema=schema)

    async def async_step_pin(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="pin", data_schema=self._pin_schema())
        try:
            entry_data = await pairing.async_pair(
                self.hass,
                self._panel_url,
                self._name,
                self._challenge_id,
                user_input["pin"].strip(),
                self._ha_url,
            )
        except _CHALLENGE_ENDED as err:
            # The challenge is dead (expired, locked, or the panel left
            # onboarding): the panel must display a fresh PIN.
            return await self._start_challenge(
                step_id="pin",
                data_schema=self._pin_schema(),
                error=_error_key(err),
            )
        except pairing.PairingError as err:
            return self.async_show_form(
                step_id="pin",
                data_schema=self._pin_schema(),
                errors={"base": _error_key(err)},
            )

        device_id = entry_data[const.CONF_DEVICE_ID]
        existing = await self.async_set_unique_id(device_id)
        target = self._reauth_entry or existing
        if target is None:
            return self.async_create_entry(title=self._name, data=entry_data)
        return await self._replace_pairing(target, entry_data)


class HabiPanelOptionsFlow(OptionsFlowWithReload):
    """Configure the standalone demo services for one panel."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                data = {
                    const.CONF_NOTIFICATION_URL: _normalise_url(
                        user_input.get(
                            const.CONF_NOTIFICATION_URL,
                            const.DEFAULT_NOTIFICATION_URL,
                        )
                        or const.DEFAULT_NOTIFICATION_URL
                    ),
                    const.CONF_TIME_URL: _normalise_url(
                        user_input.get(const.CONF_TIME_URL, const.DEFAULT_TIME_URL)
                        or const.DEFAULT_TIME_URL
                    ),
                }
            except ValueError:
                errors["base"] = "invalid_url"
            else:
                return self.async_create_entry(title="", data=data)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        const.CONF_NOTIFICATION_URL,
                        default=options.get(
                            const.CONF_NOTIFICATION_URL,
                            const.DEFAULT_NOTIFICATION_URL,
                        ),
                    ): cv.string,
                    vol.Optional(
                        const.CONF_TIME_URL,
                        default=options.get(
                            const.CONF_TIME_URL, const.DEFAULT_TIME_URL
                        ),
                    ): cv.string,
                }
            ),
            errors=errors,
        )
