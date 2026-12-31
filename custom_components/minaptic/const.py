"""Constants for the Minaptic integration."""

from homeassistant.const import Platform

DOMAIN = "minaptic"

CONF_DEVICE_TYPE = "device_type"
CONF_DEVICE_NAME = "device_name"
CONF_KEY = "key"

DEVICE_TYPE_PILOTLIGHT = "pilotlight"
DEVICE_TYPE_EARSHOT = "earshot"

DEFAULT_PORT = 80
DEFAULT_SCAN_INTERVAL = 5

PLATFORMS: list[Platform] = [
    Platform.LIGHT,
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.BUTTON,
]

LIGHT_MODE_OPTIONS: dict[int, str] = {
    0: "Auto",
    1: "Torch",
    2: "RGB",
    3: "Both",
    4: "Off",
}
LIGHT_MODE_TO_CODE: dict[str, int] = {v: k for k, v in LIGHT_MODE_OPTIONS.items()}

EARSHOT_PATTERNS: dict[str, str] = {
    "smoke": "Smoke Alarm (T3)",
    "co": "CO Alarm (T4)",
    "doorbell": "Doorbell Chime",
    "lg_chime": "LG Appliance",
    "samsung_chime": "Samsung Appliance",
    "bosch_chime": "Bosch Appliance",
    "custom": "Custom",
}
# Detectors the firmware dropped. Older firmware still lists them.
EARSHOT_RETIRED_PATTERNS: tuple[str, ...] = ("glass_break", "dog_bark")
