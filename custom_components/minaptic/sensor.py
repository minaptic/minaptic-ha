"""Sensor platform for Minaptic PilotLight and EarShot."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    UnitOfElectricPotential,
    UnitOfFrequency,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MinapticConfigEntry
from .const import DEVICE_TYPE_EARSHOT, DEVICE_TYPE_PILOTLIGHT
from .coordinator import MinapticCoordinator


@dataclass(frozen=True, kw_only=True)
class MinapticSensorDescription(SensorEntityDescription):
    """Describes a Minaptic sensor."""

    json_key: str


PILOTLIGHT_SENSORS: tuple[MinapticSensorDescription, ...] = (
    MinapticSensorDescription(
        key="battery_pct",
        json_key="battery_pct",
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
    ),
    MinapticSensorDescription(
        key="battery_mv",
        json_key="battery_mv",
        name="Battery Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    MinapticSensorDescription(
        key="lux",
        json_key="lux",
        name="Illuminance",
        device_class=SensorDeviceClass.ILLUMINANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=LIGHT_LUX,
    ),
    MinapticSensorDescription(
        key="radio_mode",
        json_key="radio_mode",
        name="Radio Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

EARSHOT_SENSORS: tuple[MinapticSensorDescription, ...] = (
    MinapticSensorDescription(
        key="last_freq_hz",
        json_key="last_freq_hz",
        name="Peak Frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
    ),
    MinapticSensorDescription(
        key="last_snr_db",
        json_key="last_snr_db",
        name="Signal-to-Noise Ratio",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    MinapticSensorDescription(
        key="noise_floor_dbfs",
        json_key="noise_floor_dbfs",
        name="Noise Floor",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="dBFS",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    MinapticSensorDescription(
        key="doorbell_count",
        json_key="doorbell_count",
        name="Doorbell Count",
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    MinapticSensorDescription(
        key="bark_count",
        json_key="bark_count",
        name="Bark Count",
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    MinapticSensorDescription(
        key="radio_mode",
        json_key="radio_mode",
        name="Radio Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinapticConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Minaptic sensors."""
    coordinator = entry.runtime_data
    descs = (
        EARSHOT_SENSORS
        if coordinator.device_type == DEVICE_TYPE_EARSHOT
        else PILOTLIGHT_SENSORS
    )
    async_add_entities(MinapticSensor(coordinator, desc) for desc in descs)


class MinapticSensor(CoordinatorEntity[MinapticCoordinator], SensorEntity):
    """Generic sensor backed by a key in /api/status."""

    _attr_has_entity_name = True
    entity_description: MinapticSensorDescription

    def __init__(
        self,
        coordinator: MinapticCoordinator,
        description: MinapticSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.unique_device_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data
        if data is None:
            return None
        return data.get(self.entity_description.json_key)
