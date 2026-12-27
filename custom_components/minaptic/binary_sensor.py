"""Binary sensor platform for Minaptic PilotLight and EarShot."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import DEVICE_TYPE_EARSHOT, DEVICE_TYPE_PILOTLIGHT, DOMAIN, EARSHOT_RETIRED_PATTERNS
from .coordinator import MinapticCoordinator


@dataclass(frozen=True, kw_only=True)
class MinapticBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Minaptic binary sensor backed by a boolean status key."""

    json_key: str


@dataclass(frozen=True, kw_only=True)
class EarShotPatternBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an EarShot binary sensor active when active_pattern matches and triggered."""

    pattern_key: str


PILOTLIGHT_BINARY_SENSORS: tuple[MinapticBinarySensorDescription, ...] = (
    MinapticBinarySensorDescription(
        key="mains_online",
        json_key="mains_online",
        name="Mains Power",
        device_class=BinarySensorDeviceClass.POWER,
    ),
    MinapticBinarySensorDescription(
        key="motion",
        json_key="motion",
        name="Motion",
        device_class=BinarySensorDeviceClass.MOTION,
    ),
)

EARSHOT_DIRECT_BINARY_SENSORS: tuple[MinapticBinarySensorDescription, ...] = (
    MinapticBinarySensorDescription(
        key="triggered",
        json_key="triggered",
        name="Sound Detected",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    MinapticBinarySensorDescription(
        key="learning",
        json_key="learning",
        name="Learning Mode",
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
)

EARSHOT_PATTERN_BINARY_SENSORS: tuple[EarShotPatternBinarySensorDescription, ...] = (
    EarShotPatternBinarySensorDescription(
        key="smoke_alarm",
        pattern_key="smoke",
        name="Smoke Alarm",
        device_class=BinarySensorDeviceClass.SMOKE,
    ),
    EarShotPatternBinarySensorDescription(
        key="co_alarm",
        pattern_key="co",
        name="CO Alarm",
        device_class=BinarySensorDeviceClass.CO,
    ),
    EarShotPatternBinarySensorDescription(
        key="doorbell",
        pattern_key="doorbell",
        name="Doorbell",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    EarShotPatternBinarySensorDescription(
        key="lg_chime",
        pattern_key="lg_chime",
        name="LG Appliance",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    EarShotPatternBinarySensorDescription(
        key="samsung_chime",
        pattern_key="samsung_chime",
        name="Samsung Appliance",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    EarShotPatternBinarySensorDescription(
        key="bosch_chime",
        pattern_key="bosch_chime",
        name="Bosch Appliance",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    EarShotPatternBinarySensorDescription(
        key="custom_sound",
        pattern_key="custom",
        name="Custom Sound",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Minaptic binary sensors."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = []

    if coordinator.device_type == DEVICE_TYPE_PILOTLIGHT:
        entities.extend(
            MinapticBinarySensor(coordinator, desc) for desc in PILOTLIGHT_BINARY_SENSORS
        )
    elif coordinator.device_type == DEVICE_TYPE_EARSHOT:
        registry = er.async_get(hass)
        for key in EARSHOT_RETIRED_PATTERNS:
            if entity_id := registry.async_get_entity_id(
                "binary_sensor", DOMAIN, f"{coordinator.unique_device_id}_{key}"
            ):
                registry.async_remove(entity_id)
        entities.extend(
            MinapticBinarySensor(coordinator, desc) for desc in EARSHOT_DIRECT_BINARY_SENSORS
        )
        entities.extend(
            EarShotPatternBinarySensor(coordinator, desc)
            for desc in EARSHOT_PATTERN_BINARY_SENSORS
        )

    async_add_entities(entities)


class MinapticBinarySensor(CoordinatorEntity[MinapticCoordinator], BinarySensorEntity):
    """Generic binary sensor backed by a boolean key in /api/status."""

    _attr_has_entity_name = True
    entity_description: MinapticBinarySensorDescription

    def __init__(
        self,
        coordinator: MinapticCoordinator,
        description: MinapticBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.unique_device_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if data is None or self.entity_description.json_key not in data:
            return None
        return bool(data[self.entity_description.json_key])


class EarShotPatternBinarySensor(CoordinatorEntity[MinapticCoordinator], BinarySensorEntity):
    """Binary sensor for a specific EarShot detection pattern."""

    _attr_has_entity_name = True
    entity_description: EarShotPatternBinarySensorDescription

    def __init__(
        self,
        coordinator: MinapticCoordinator,
        description: EarShotPatternBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.unique_device_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if data is None:
            return None
        return bool(
            data.get("triggered") and data.get("active_pattern") == self.entity_description.pattern_key
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        if self.entity_description.pattern_key != "custom":
            return None
        custom = data.get("custom") or {}
        return {
            "configured": bool(custom.get("configured", False)),
            "custom_name": custom.get("name"),
            "profile": custom.get("profile", "melody"),
            "target_hz": custom.get("target_hz"),
            "note_count": custom.get("note_count"),
        }
