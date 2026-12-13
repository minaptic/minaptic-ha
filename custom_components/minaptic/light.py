"""Light platform for Minaptic PilotLight (Nightlight RGB + Flashlight Torch)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import DEVICE_TYPE_PILOTLIGHT
from .coordinator import MinapticCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up PilotLight lights."""
    coordinator = entry.runtime_data
    if coordinator.device_type != DEVICE_TYPE_PILOTLIGHT:
        return
    async_add_entities(
        [
            PilotLightNightlight(coordinator),
            PilotLightFlashlight(coordinator),
        ]
    )


class PilotLightNightlight(CoordinatorEntity[MinapticCoordinator], LightEntity):
    """PilotLight RGB ambient nightlight."""

    _attr_has_entity_name = True
    _attr_name = "Nightlight"
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_nightlight"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("rgb_on", False))

    @property
    def brightness(self) -> int | None:
        level = (self.coordinator.data or {}).get("rgb_level")
        if level is None:
            return None
        return max(0, min(255, round(int(level) * 255 / 100)))

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        data = self.coordinator.data or {}
        if "rgb_r" not in data:
            return None
        return (
            int(data.get("rgb_r", 255)),
            int(data.get("rgb_g", 165)),
            int(data.get("rgb_b", 64)),
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        payload: dict[str, Any] = {"rgb_on": True}
        if ATTR_BRIGHTNESS in kwargs:
            payload["rgb_level"] = max(1, min(100, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255)))
        if ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            payload["r"] = int(r)
            payload["g"] = int(g)
            payload["b"] = int(b)
        await self.coordinator.client.async_set_control(payload)
        await self.coordinator.async_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_control({"rgb_on": False})
        await self.coordinator.async_refresh()


class PilotLightFlashlight(CoordinatorEntity[MinapticCoordinator], LightEntity):
    """PilotLight high-output flashlight/torch beam."""

    _attr_has_entity_name = True
    _attr_name = "Flashlight"
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, coordinator: MinapticCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.unique_device_id}_flashlight"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return bool((self.coordinator.data or {}).get("torch_on", False))

    @property
    def brightness(self) -> int | None:
        level = (self.coordinator.data or {}).get("torch_level")
        if level is None:
            return None
        return max(0, min(255, round(int(level) * 255 / 100)))

    async def async_turn_on(self, **kwargs: Any) -> None:
        payload: dict[str, Any] = {"torch_on": True}
        if ATTR_BRIGHTNESS in kwargs:
            payload["torch_level"] = max(1, min(100, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255)))
        await self.coordinator.client.async_set_control(payload)
        await self.coordinator.async_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.async_set_control({"torch_on": False})
        await self.coordinator.async_refresh()
