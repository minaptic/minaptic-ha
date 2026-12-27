# Minaptic for Home Assistant

Home Assistant custom integration (HACS-compatible) for **Minaptic PilotLight** and **Minaptic EarShot** devices over local Wi-Fi.

## Features

- **Automatic Discovery (mDNS / Zeroconf):** Detects `_pilotlight._tcp.local.` and `_earshot._tcp.local.` devices on your LAN, or add manually by IP/hostname.
- **PilotLight entities:**
  - Lights: **Nightlight** (RGB + brightness), **Flashlight** (brightness)
  - Select: **Light Mode** (`Auto`, `Torch`, `RGB`, `Both`, `Off`)
  - Binary Sensors: **Mains Power**, **Motion**
  - Sensors: **Battery**, **Battery Voltage**, **Illuminance**, **Radio Mode**
  - Button: **Switch to Zigbee Mode**
- **EarShot entities:**
  - Select: **Detection Pattern** (`Smoke Alarm (T3)`, `CO Alarm (T4)`, `Doorbell Chime`, `LG Appliance`, `Samsung Appliance`, `Bosch Appliance`, `Custom`)
  - Binary Sensors: **Sound Detected**, **Learning Mode**, **Smoke Alarm**, **CO Alarm**, **Doorbell**, **LG Appliance**, **Samsung Appliance**, **Bosch Appliance**, **Custom Sound** (with custom melody/cadence attributes)
  - Sensors: **Active Pattern**, **Trigger Count**, **Peak Frequency**, **Signal-to-Noise Ratio**, **Noise Floor**, **Radio Mode**
  - Number: **Sensitivity** (`1–10`)
  - Buttons: **Clear Alarms**, **Switch to Zigbee Mode**

## Installation

### Wi-Fi Mode (Home Assistant Integration)
1. Copy `custom_components/minaptic` into your Home Assistant `config/custom_components/` directory (or add this repository in HACS as a Custom Repository of type **Integration**).
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → Minaptic** (or accept the auto-discovered device).

If the device's firmware needs pairing, Home Assistant asks you to press the button on the device while its light blinks. Readings work without pairing, but changes don't.

### Zigbee Mode (Zigbee2MQTT)
1. Copy `zigbee2mqtt/pilotlight.mjs` and `zigbee2mqtt/earshot.mjs` into your Zigbee2MQTT `data/external_converters/` directory.
2. Restart Zigbee2MQTT and enable Permit Join while pairing PilotLight or EarShot in Zigbee mode.

