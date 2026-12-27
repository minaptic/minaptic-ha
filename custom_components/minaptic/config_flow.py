"""Config flow for Minaptic (PilotLight & EarShot)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_ZEROCONF,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.util.hass_dict import HassKey

from .api import (
    MinapticApiClient,
    MinapticApiError,
    MinapticPairingError,
    detect_device_type,
    device_name,
    is_device,
    pairing_required,
)
from .const import (
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    CONF_KEY,
    DEFAULT_PORT,
    DEVICE_TYPE_EARSHOT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# Per device, so they outlive a closed prompt
_REQUEST_IDS: HassKey[dict[str, str]] = HassKey(f"{DOMAIN}_request_ids")
_ADDRESSES: HassKey[dict[str, tuple[str, int]]] = HassKey(f"{DOMAIN}_addresses")


def _friendly_name(status: dict[str, Any], device_type: str, fallback: str) -> str:
    mdns = device_name(status)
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
        self._pairing_required = False
        self._entry_data: dict[str, Any] = {}
        self._pair_task: asyncio.Task[str] | None = None
        self._pair_error: str | None = None

    async def _probe(self, host: str, port: int) -> tuple[str, str, str]:
        """Connect to device and return (unique_id, device_type, display_name)."""
        session = async_get_clientsession(self.hass)
        client = MinapticApiClient(session, host, port)
        status = await client.async_get_status()
        device_type = detect_device_type(status)
        self._pairing_required = pairing_required(status)
        name = _friendly_name(status, device_type, host)
        mdns = device_name(status).lower()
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
                return await self._pair_or_create(host, port, device_type, name)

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

        # A prompt that is already open for this device needs the latest address
        self.hass.data.setdefault(_ADDRESSES, {})[unique_id] = (host, port)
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
            host, port = self.hass.data[_ADDRESSES][self.unique_id]
            return await self._pair_or_create(
                host,
                port,
                self._discovered_type,
                self._discovered_name,
            )

        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": self._discovered_name,
                "host": self._discovered_host,
                "type": "EarShot" if self._discovered_type == DEVICE_TYPE_EARSHOT else "PilotLight",
            },
        )

    async def _pair_or_create(
        self, host: str, port: int, device_type: str, name: str
    ) -> ConfigFlowResult:
        """Add the device, after pairing if its firmware needs that."""
        self._entry_data = {
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_DEVICE_TYPE: device_type,
            CONF_DEVICE_NAME: name,
        }
        if self._pairing_required:
            return await self.async_step_pair()
        return self.async_create_entry(title=name, data=self._entry_data)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Pair again, because the device refused our key or now needs one."""
        self._entry_data = dict(entry_data)
        return await self.async_step_pair()

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain pairing, and start it when the user submits."""
        if user_input is not None:
            self._pair_error = None
            return await self.async_step_press_button()
        return self.async_show_form(
            step_id="pair",
            description_placeholders={"name": self._entry_data.get(CONF_DEVICE_NAME, "the device")},
            errors={"base": self._pair_error} if self._pair_error else {},
        )

    async def _pair(self) -> str:
        client = MinapticApiClient(
            async_get_clientsession(self.hass),
            self._entry_data[CONF_HOST],
            self._entry_data.get(CONF_PORT, DEFAULT_PORT),
        )
        entry = self._get_reauth_entry() if self.source == SOURCE_REAUTH else None
        try:
            status = await client.async_get_status()
        except MinapticApiError as err:
            raise MinapticPairingError("cannot_connect") from err
        if not is_device(status, entry.unique_id if entry else self.unique_id):
            raise MinapticPairingError("wrong_device")

        # Reusing the id continues a request that was left waiting when a prompt was closed
        ids = self.hass.data.setdefault(_REQUEST_IDS, {})
        name = self._entry_data[CONF_DEVICE_NAME]
        key = await client.async_pair(ids.setdefault(name, secrets.token_hex(8)))
        ids.pop(name, None)
        if entry:  # Save and use it now, in case nobody looks at the prompt again
            self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_KEY: key})
            if entry.state is ConfigEntryState.LOADED:
                entry.runtime_data.client.set_key(key)
        return key

    async def async_step_press_button(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for the button press on the device."""
        if self._pair_task is None:
            if self.source == SOURCE_REAUTH:  # The address may have changed since the prompt opened
                self._entry_data = dict(self._get_reauth_entry().data)
            elif self.source == SOURCE_ZEROCONF:
                host, port = self.hass.data[_ADDRESSES][self.unique_id]
                self._entry_data |= {CONF_HOST: host, CONF_PORT: port}
            self._pair_task = self.hass.async_create_task(self._pair())
        if not self._pair_task.done():
            return self.async_show_progress(
                step_id="press_button",
                progress_action="press_button",
                progress_task=self._pair_task,
            )
        task, self._pair_task = self._pair_task, None
        try:
            self._entry_data[CONF_KEY] = task.result()
        except MinapticPairingError as err:
            self._pair_error = err.reason
            return self.async_show_progress_done(next_step_id="pair")
        return self.async_show_progress_done(next_step_id="paired")

    async def async_step_paired(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the key."""
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates={CONF_KEY: self._entry_data[CONF_KEY]}
            )
        return self.async_create_entry(
            title=self._entry_data[CONF_DEVICE_NAME], data=self._entry_data
        )
