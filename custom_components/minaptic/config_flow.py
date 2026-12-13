"""Config flow for Minaptic (PilotLight & EarShot)."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import MinapticApiClient, MinapticApiError, detect_device_type
from .const import (
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    DEFAULT_PORT,
    DEVICE_TYPE_EARSHOT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _friendly_name(status: dict[str, Any], device_type: str, fallback: str) -> str:
    mdns = str(status.get("mdns", "")).strip().removesuffix(".local")
    if mdns:
        return mdns
    prefix = "EarShot" if device_type == DEVICE_TYPE_EARSHOT else "PilotLight"
    return f"{prefix} ({fallback})"


class MinapticConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Minaptic devices."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_host: str | None = None
        self._discovered_port: int = DEFAULT_PORT
        self._discovered_type: str | None = None
        self._discovered_name: str | None = None

    async def _probe(self, host: str, port: int) -> tuple[str, str, str]:
        """Connect to device and return (unique_id, device_type, display_name)."""
        session = async_get_clientsession(self.hass)
        client = MinapticApiClient(session, host, port)
        status = await client.async_get_status()
        device_type = detect_device_type(status)
        name = _friendly_name(status, device_type, host)
        mdns = str(status.get("mdns", "")).strip().removesuffix(".local").lower()
        unique_id = mdns or f"{device_type}_{host}_{port}"
        return unique_id, device_type, name

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup by IP address or hostname."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input.get(CONF_PORT, DEFAULT_PORT))
            try:
                unique_id, device_type, name = await self._probe(host, port)
            except MinapticApiError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error probing Minaptic device at %s:%s", host, port)
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_DEVICE_TYPE: device_type,
                        CONF_DEVICE_NAME: name,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle automatic discovery via mDNS (_pilotlight._tcp / _earshot._tcp)."""
        host = discovery_info.host
        port = discovery_info.port or DEFAULT_PORT
        try:
            unique_id, device_type, name = await self._probe(host, port)
        except MinapticApiError:
            return self.async_abort(reason="cannot_connect")

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

        self._discovered_host = host
        self._discovered_port = port
        self._discovered_type = device_type
        self._discovered_name = name

        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered Minaptic device."""
        assert self._discovered_host is not None
        assert self._discovered_type is not None
        assert self._discovered_name is not None

        if user_input is not None:
            return self.async_create_entry(
                title=self._discovered_name,
                data={
                    CONF_HOST: self._discovered_host,
                    CONF_PORT: self._discovered_port,
                    CONF_DEVICE_TYPE: self._discovered_type,
                    CONF_DEVICE_NAME: self._discovered_name,
                },
            )

        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": self._discovered_name,
                "host": self._discovered_host,
                "type": "EarShot" if self._discovered_type == DEVICE_TYPE_EARSHOT else "PilotLight",
            },
        )
