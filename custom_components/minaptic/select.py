"""Select platform for Minaptic PilotLight light mode."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import (
    DEVICE_TYPE_PILOTLIGHT,
    LIGHT_MODE_OPTIONS,
    LIGHT_MODE_TO_CODE,
)
from .coordinator import MinapticCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up PilotLight select entities."""
    coordinator = entry.runtime_data
    if coordinator.device_type != DEVICE_TYPE_PILOTLIGHT:
        return
    async_add_entities([PilotLightModeSelect(coordinator)])


class PilotLightModeSelect(CoordinatorEntity[MinapticCoordinator], SelectEntity):
    """Select entity for PilotLight manual/auto light mode."""

    _attr_has_entity_name = True
    _attr_name = "Light Mode"
    _attr_options = list(LIGHT_MODE_OPTIONS.values())

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_light_mode"
        self._attr_device_info = coordinator.device_info

    @property
    def current_option(self) -> str | None:
        code = (self.coordinator.data or {}).get("light_mode")
        if code is None:
            return None
        return LIGHT_MODE_OPTIONS.get(int(code), "Auto")

    async def async_select_option(self, option: str) -> None:
        code = LIGHT_MODE_TO_CODE[option]
        await self.coordinator.client.async_set_control({"light_mode": code})
        await self.coordinator.async_refresh()
