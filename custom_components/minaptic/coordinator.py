"""DataUpdateCoordinator for Minaptic devices."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MinapticApiClient, MinapticApiError, detect_device_type, pairing_required
from .const import (
    CONF_KEY,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_TYPE_EARSHOT,
    DEVICE_TYPE_PILOTLIGHT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class MinapticCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator that polls a single Minaptic PilotLight or EarShot device."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        client: MinapticApiClient,
        device_type: str,
        device_name: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{device_name}",
            config_entry=config_entry,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.client = client
        self.device_type = device_type
        self.device_name = device_name
        self.config_data: dict[str, Any] = {}
        self._asked_to_pair = False

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            status = await self.client.async_get_status()
        except MinapticApiError as err:
            raise UpdateFailed(f"Failed to fetch status: {err}") from err

        # Readings work without a key, so this asks once instead of failing the update
        if (
            pairing_required(status)
            and not self.config_entry.data.get(CONF_KEY)
            and not self._asked_to_pair
        ):
            self._asked_to_pair = True
            self.config_entry.async_start_reauth(self.hass)

        self.device_type = detect_device_type(status)
        if self.device_type == DEVICE_TYPE_PILOTLIGHT and not self.config_data:
            try:
                self.config_data = await self.client.async_get_config()
            except MinapticApiError:
                _LOGGER.debug("Optional /api/config fetch failed for %s", self.device_name)
        return status

    @property
    def unique_device_id(self) -> str:
        """Stable identifier for device registry."""
        return self.config_entry.unique_id or self.config_entry.entry_id

    @property
    def device_info(self) -> DeviceInfo:
        """Return Home Assistant DeviceInfo for this Minaptic device."""
        status = self.data or {}
        model = "EarShot" if self.device_type == DEVICE_TYPE_EARSHOT else "PilotLight"
        sw_version = status.get("fw_version") or status.get("version") or None
        return DeviceInfo(
            identifiers={(DOMAIN, self.unique_device_id)},
            manufacturer="Minaptic",
            model=model,
            name=self.device_name,
            sw_version=sw_version,
            configuration_url=self.client.base_url,
        )
