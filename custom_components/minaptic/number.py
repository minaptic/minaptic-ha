"""Number platform for Minaptic EarShot sensitivity."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import DEVICE_TYPE_EARSHOT
from .coordinator import MinapticCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up EarShot number entities."""
    coordinator = entry.runtime_data
    if coordinator.device_type != DEVICE_TYPE_EARSHOT:
        return
    async_add_entities([EarShotSensitivityNumber(coordinator)])


class EarShotSensitivityNumber(CoordinatorEntity[MinapticCoordinator], NumberEntity):
    """Number entity for EarShot audio detection sensitivity (1-10)."""

    _attr_has_entity_name = True
    _attr_name = "Sensitivity"
    _attr_native_min_value = 1
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_sensitivity"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> float | None:
        val = (self.coordinator.data or {}).get("sensitivity")
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.client.async_set_sensitivity(int(round(value)))
        await self.coordinator.async_refresh()
