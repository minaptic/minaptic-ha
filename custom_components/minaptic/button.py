"""Button platform for Minaptic PilotLight and EarShot."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    """Set up Minaptic button entities."""
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [MinapticSwitchToZigbeeButton(coordinator)]
    if coordinator.device_type == DEVICE_TYPE_EARSHOT:
        entities.append(EarShotClearAlarmsButton(coordinator))
    async_add_entities(entities)


class EarShotClearAlarmsButton(CoordinatorEntity[MinapticCoordinator], ButtonEntity):
    """Button to clear active EarShot alerts."""

    _attr_has_entity_name = True
    _attr_name = "Clear Alarms"

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_clear_alarms"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        await self.coordinator.client.async_clear_alarms()
        await self.coordinator.async_refresh()


class MinapticSwitchToZigbeeButton(CoordinatorEntity[MinapticCoordinator], ButtonEntity):
    """Button to switch a Minaptic device from Wi-Fi mode to Zigbee mode."""

    _attr_has_entity_name = True
    _attr_name = "Switch to Zigbee Mode"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_switch_zigbee"
        self._attr_device_info = coordinator.device_info

    async def async_press(self) -> None:
        await self.coordinator.client.async_switch_radio_mode("zigbee")
