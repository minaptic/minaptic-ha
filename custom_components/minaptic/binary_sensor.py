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
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import DEVICE_TYPE_EARSHOT, DEVICE_TYPE_PILOTLIGHT
from .coordinator import MinapticCoordinator


@dataclass(frozen=True, kw_only=True)
class MinapticBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Minaptic binary sensor."""

    json_key: str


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

EARSHOT_BINARY_SENSORS: tuple[MinapticBinarySensorDescription, ...] = (
    MinapticBinarySensorDescription(
        key="smoke_alarm",
        json_key="smoke_alarm",
        name="Smoke Alarm",
        device_class=BinarySensorDeviceClass.SMOKE,
    ),
    MinapticBinarySensorDescription(
        key="co_alarm",
        json_key="co_alarm",
        name="CO Alarm",
        device_class=BinarySensorDeviceClass.CO,
    ),
    MinapticBinarySensorDescription(
        key="glass_break",
        json_key="glass_break",
        name="Glass Break",
        device_class=BinarySensorDeviceClass.SAFETY,
    ),
    MinapticBinarySensorDescription(
        key="doorbell",
        json_key="doorbell",
        name="Doorbell",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    MinapticBinarySensorDescription(
        key="water_running",
        json_key="water_running",
        name="Water Running",
        device_class=BinarySensorDeviceClass.MOISTURE,
    ),
    MinapticBinarySensorDescription(
        key="bark_alert",
        json_key="bark_alert",
        name="Bark Alert",
        device_class=BinarySensorDeviceClass.SOUND,
    ),
    MinapticBinarySensorDescription(
        key="learning",
        json_key="learning",
        name="Learning Mode",
        device_class=BinarySensorDeviceClass.RUNNING,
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
        entities.extend(
            MinapticBinarySensor(coordinator, desc) for desc in EARSHOT_BINARY_SENSORS
        )
        slots = (coordinator.data or {}).get("slots") or []
        for idx, slot_obj in enumerate(slots):
            slot_idx = int(slot_obj.get("slot", idx))
            entities.append(EarShotSlotBinarySensor(coordinator, slot_idx))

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


class EarShotSlotBinarySensor(CoordinatorEntity[MinapticCoordinator], BinarySensorEntity):
    """Binary sensor for an EarShot learned appliance sound slot."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.SOUND

    def __init__(self, coordinator: MinapticCoordinator, slot_index: int) -> None:
        super().__init__(coordinator)
        self._slot_index = slot_index
        self._attr_unique_id = f"{coordinator.unique_device_id}_slot_{slot_index}"
        self._attr_device_info = coordinator.device_info

    def _slot_data(self) -> dict[str, Any] | None:
        slots = (self.coordinator.data or {}).get("slots") or []
        for item in slots:
            if int(item.get("slot", -1)) == self._slot_index:
                return item
        if 0 <= self._slot_index < len(slots):
            return slots[self._slot_index]
        return None

    @property
    def name(self) -> str:
        slot = self._slot_data()
        if slot and slot.get("enabled") and slot.get("name"):
            return str(slot["name"])
        return f"Appliance Slot {self._slot_index + 1}"

    @property
    def is_on(self) -> bool:
        slot = self._slot_data()
        return bool(slot and slot.get("active", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slot = self._slot_data() or {}
        return {
            "slot": self._slot_index,
            "enabled": bool(slot.get("enabled", False)),
            "target_hz": slot.get("target_hz", 0),
            "note_count": slot.get("note_count", 0),
            "trigger_count": slot.get("trigger_count", 0),
        }
