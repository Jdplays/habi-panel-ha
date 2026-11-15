"""Discovery-first config flow for a Habi Panel."""

from typing import Any, override
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from . import const, pairing


def _normalise_url(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = f"http://{value}"
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or parts.hostname is None:
        raise ValueError
    if parts.username is not None or parts.password is not None:
        raise ValueError
    return value.rstrip("/")


def _default_ha_url(flow: ConfigFlow) -> str:
    return flow.hass.config.internal_url or flow.hass.config.external_url or ""


_PAIRING_ERRORS: dict[type[pairing.PairingError], str] = {
    pairing.PinInvalid: "invalid_pin",
    pairing.ChallengeExpired: "challenge_expired",
    pairing.TooManyAttempts: "too_many_attempts",
    pairing.PanelUnreachable: "panel_unreachable",
    pairing.TokenDeliveryFailed: "token_delivery_failed",
}


class HabiPanelConfigFlow(ConfigFlow, domain=const.DOMAIN):
    """Pair a discovered or manually addressed panel."""

    VERSION = 1

    def __init__(self) -> None:
        self._panel_url = ""
        self._name = "Habi Panel"
        self._ha_url = ""
        self._challenge_id = ""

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

    async def _start_challenge(self) -> ConfigFlowResult:
        try:
            self._challenge_id = await pairing.async_start_pairing(
                self.hass, self._panel_url
            )
        except pairing.PairingError:
            return self.async_show_form(
                step_id="user",
                data_schema=self._connection_schema(),
                errors={"base": "panel_unreachable"},
            )
        return await self.async_step_pin()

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
        return await self._start_challenge()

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
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        schema = vol.Schema(
            {
                vol.Required(const.CONF_NAME, default=self._name): cv.string,
                vol.Required(
                    const.CONF_HA_URL, default=self._ha_url or _default_ha_url(self)
                ): cv.string,
            }
        )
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
        return await self._start_challenge()

    async def async_step_pin(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        schema = vol.Schema({vol.Required("pin"): cv.string})
        if user_input is None:
            return self.async_show_form(step_id="pin", data_schema=schema)
        try:
            entry_data = await pairing.async_pair(
                self.hass,
                self._panel_url,
                self._name,
                self._challenge_id,
                user_input["pin"].strip(),
                self._ha_url,
            )
        except pairing.PairingError as err:
            error_key = next(
                key
                for error_type, key in _PAIRING_ERRORS.items()
                if isinstance(err, error_type)
            )
            return self.async_show_form(
                step_id="pin", data_schema=schema, errors={"base": error_key}
            )

        device_id = entry_data[const.CONF_DEVICE_ID]
        existing = await self.async_set_unique_id(device_id)
        if existing is not None:
            user = await self.hass.auth.async_get_user(entry_data[const.CONF_USER_ID])
            if user is not None:
                await self.hass.auth.async_remove_user(user)
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title=self._name, data=entry_data)
