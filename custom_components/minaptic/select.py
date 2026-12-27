"""Select platform for Minaptic PilotLight light mode and EarShot active pattern."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import (
    DEVICE_TYPE_EARSHOT,
    DEVICE_TYPE_PILOTLIGHT,
    EARSHOT_PATTERNS,
    EARSHOT_RETIRED_PATTERNS,
    LIGHT_MODE_OPTIONS,
    LIGHT_MODE_TO_CODE,
)
from .coordinator import MinapticCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Minaptic select entities."""
    coordinator = entry.runtime_data
    if coordinator.device_type == DEVICE_TYPE_PILOTLIGHT:
        async_add_entities([PilotLightModeSelect(coordinator)])
    elif coordinator.device_type == DEVICE_TYPE_EARSHOT:
        async_add_entities([EarShotPatternSelect(coordinator)])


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


class EarShotPatternSelect(CoordinatorEntity[MinapticCoordinator], SelectEntity):
    """Select entity for EarShot active acoustic detection pattern."""

    _attr_has_entity_name = True
    _attr_name = "Detection Pattern"

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_active_pattern"
        self._attr_device_info = coordinator.device_info

    def _pattern_map(self) -> dict[str, str]:
        patterns = (self.coordinator.data or {}).get("patterns")
        if isinstance(patterns, list) and patterns:
            mapping: dict[str, str] = {}
            for item in patterns:
                key = item.get("key")
                label = item.get("label") or EARSHOT_PATTERNS.get(str(key), str(key))
                if key and key not in EARSHOT_RETIRED_PATTERNS:
                    mapping[str(key)] = str(label)
            if mapping:
                return mapping
        return dict(EARSHOT_PATTERNS)

    @property
    def options(self) -> list[str]:
        return list(self._pattern_map().values())

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data or {}
        key = data.get("active_pattern")
        if not key:
            return None
        return self._pattern_map().get(str(key), data.get("active_pattern_label"))

    async def async_select_option(self, option: str) -> None:
        for key, label in self._pattern_map().items():
            if label == option or key == option:
                await self.coordinator.client.async_set_pattern(key)
                await self.coordinator.async_refresh()
                return
