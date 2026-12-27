"""End-to-end test that runs inside the live Home Assistant container.

Verifies that Home Assistant's own loader, config flow (user + zeroconf),
DataUpdateCoordinator, and all 6 platforms (light, binary_sensor, sensor,
select, number, button) load and execute cleanly for both PilotLight and EarShot.
"""

from __future__ import annotations

import asyncio
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import tempfile
import threading
from typing import Any

from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component


class MockMinapticServer:
    """In-process HTTP server simulating a PilotLight or EarShot device."""

    def __init__(self, status: dict[str, Any], config: dict[str, Any] | None = None) -> None:
        self.status = dict(status)
        self.config = dict(config or {})
        self.requests: list[tuple[str, str, dict[str, Any] | None]] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, data: dict[str, Any]) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parent.requests.append(("GET", self.path, None))
                if self.path == "/api/status":
                    self._send(200, parent.status)
                elif self.path == "/api/config":
                    self._send(200, parent.config)
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                parent.requests.append(("POST", self.path, body))
                if self.path == "/api/control":
                    for k in ("rgb_on", "rgb_level", "torch_on", "torch_level", "light_mode"):
                        if k in body:
                            parent.status[k] = body[k]
                    if "r" in body:
                        parent.status["rgb_r"] = body["r"]
                        parent.status["rgb_g"] = body["g"]
                        parent.status["rgb_b"] = body["b"]
                    self._send(200, {"ok": True})
                elif self.path == "/api/config":
                    if "sensitivity" in body:
                        parent.status["sensitivity"] = body["sensitivity"]
                    self._send(200, {"ok": True})
                elif self.path == "/api/clear_alert":
                    parent.status["triggered"] = False
                    self._send(200, {"ok": True})
                elif self.path == "/api/mode":
                    parent.status["radio_mode"] = body.get("radio_mode", "zigbee")
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2)


async def run_test() -> None:
    pl_srv = MockMinapticServer(
        status={
            "radio_mode": "wifi",
            "mains_online": True,
            "battery_mv": 4110,
            "battery_pct": 94,
            "lux": 14.5,
            "motion": True,
            "light_mode": 0,
            "torch_on": False,
            "torch_level": 80,
            "rgb_on": True,
            "rgb_level": 50,
            "rgb_r": 255,
            "rgb_g": 165,
            "rgb_b": 64,
            "wifi_connected": True,
            "ap_active": False,
            "ssid": "HomeNet",
            "ap_ssid": "",
            "ip": "127.0.0.1",
            "mdns": "pilotlight-7d34",
            "version": "0.1.0",
        },
        config={"auto_mode": 3},
    )
    es_srv = MockMinapticServer(
        status={
            "device_type": "earshot",
            "fw_version": "0.1.0",
            "radio_mode": "wifi",
            "wifi_connected": True,
            "ap_active": False,
            "ssid": "HomeNet",
            "ap_ssid": "",
            "ip": "127.0.0.1",
            "mdns": "earshot-a1b2",
            "mic_ready": True,
            "patterns": [   # older firmware still lists the retired patterns
                {"id": 0, "key": "smoke", "label": "Smoke Alarm (T3)"},
                {"id": 1, "key": "co", "label": "CO Alarm (T4)"},
                {"id": 2, "key": "doorbell", "label": "Doorbell Chime"},
                {"id": 3, "key": "lg_chime", "label": "LG Appliance"},
                {"id": 4, "key": "samsung_chime", "label": "Samsung Appliance"},
                {"id": 5, "key": "glass_break", "label": "Glass Break"},
                {"id": 6, "key": "dog_bark", "label": "Dog Bark"},
                {"id": 7, "key": "custom", "label": "Custom"},
            ],
            "active_pattern": "doorbell",
            "active_pattern_id": 2,
            "active_pattern_label": "Doorbell Chime",
            "triggered": True,
            "trigger_count": 5,
            "learning": False,
            "last_freq_hz": 3100,
            "last_snr_db": 21.5,
            "noise_floor_dbfs": -53.0,
            "sensitivity": 6,
            "custom": {"configured": True, "profile": "melody", "name": "Dryer", "target_hz": 3100, "note_count": 2},
        }
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        hass = HomeAssistant(tmpdir)
        # Point custom_components to /config/custom_components
        import os
        os.symlink("/config/custom_components", os.path.join(tmpdir, "custom_components"))

        try:
            loader.async_setup(hass)
            await async_from_config_dict({"homeassistant": {"name": "Test"}}, hass)
            await hass.async_start()
            integration = await async_get_integration(hass, "minaptic")
            assert integration.domain == "minaptic"
            assert integration.name == "Minaptic"
            print(f"[PASS] Loaded integration: {integration.name} v{integration.version}")

            # 1. Test PilotLight via manual user config flow
            flow = await hass.config_entries.flow.async_init(
                "minaptic", context={"source": "user"}
            )
            assert flow["type"] == FlowResultType.FORM
            res = await hass.config_entries.flow.async_configure(
                flow["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: pl_srv.port}
            )
            assert res["type"] == FlowResultType.CREATE_ENTRY, res
            pl_entry: ConfigEntry = res["result"]
            await hass.async_block_till_done()
            assert pl_entry.state == ConfigEntryState.LOADED
            print(f"[PASS] PilotLight config entry loaded: {pl_entry.title}")

            # Verify PilotLight entities
            nl = hass.states.get("light.pilotlight_7d34_nightlight")
            fl = hass.states.get("light.pilotlight_7d34_flashlight")
            batt = hass.states.get("sensor.pilotlight_7d34_battery")
            motion = hass.states.get("binary_sensor.pilotlight_7d34_motion")
            mode = hass.states.get("select.pilotlight_7d34_light_mode")
            assert nl is not None and nl.state == "on", f"nl={nl}"
            assert fl is not None and fl.state == "off", f"fl={fl}"
            assert batt is not None and batt.state == "94", f"batt={batt}"
            assert motion is not None and motion.state == "on", f"motion={motion}"
            assert mode is not None and mode.state == "Auto", f"mode={mode}"

            # Exercise PilotLight service calls
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": "light.pilotlight_7d34_nightlight", "brightness": 204, "rgb_color": [255, 80, 0]},
                blocking=True,
            )
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": "light.pilotlight_7d34_flashlight", "brightness": 128},
                blocking=True,
            )
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": "select.pilotlight_7d34_light_mode", "option": "RGB"},
                blocking=True,
            )
            await hass.async_block_till_done()
            assert hass.states.get("light.pilotlight_7d34_flashlight").state == "on"
            assert hass.states.get("select.pilotlight_7d34_light_mode").state == "RGB"
            print("[PASS] PilotLight entities & service calls verified")

            # 2. Test EarShot via Zeroconf discovery flow
            zc = await hass.config_entries.flow.async_init(
                "minaptic",
                context={"source": "zeroconf"},
                data=ZeroconfServiceInfo(
                    ip_address="127.0.0.1",
                    ip_addresses=["127.0.0.1"],
                    hostname="earshot-a1b2.local.",
                    name="EarShot REST._earshot._tcp.local.",
                    port=es_srv.port,
                    properties={"device": "earshot"},
                    type="_earshot._tcp.local.",
                ),
            )
            assert zc["type"] == FlowResultType.FORM and zc["step_id"] == "zeroconf_confirm", zc
            zc_res = await hass.config_entries.flow.async_configure(zc["flow_id"], {})
            assert zc_res["type"] == FlowResultType.CREATE_ENTRY, zc_res
            es_entry: ConfigEntry = zc_res["result"]
            await hass.async_block_till_done()
            assert es_entry.state == ConfigEntryState.LOADED
            print(f"[PASS] EarShot zeroconf config entry loaded: {es_entry.title}")

            # Verify EarShot entities
            doorbell = hass.states.get("binary_sensor.earshot_a1b2_doorbell")
            custom = hass.states.get("binary_sensor.earshot_a1b2_custom_sound")
            pattern = hass.states.get("select.earshot_a1b2_detection_pattern")
            freq = hass.states.get("sensor.earshot_a1b2_peak_frequency")
            sens = hass.states.get("number.earshot_a1b2_sensitivity")
            assert doorbell is not None and doorbell.state == "on", f"doorbell={doorbell}"
            assert custom is not None and custom.state == "off", f"custom={custom}"
            assert custom.attributes["custom_name"] == "Dryer", f"custom={custom}"
            assert pattern is not None and pattern.state == "Doorbell Chime", f"pattern={pattern}"
            assert pattern.attributes["options"] == [
                "Smoke Alarm (T3)", "CO Alarm (T4)", "Doorbell Chime", "LG Appliance", "Samsung Appliance", "Custom",
            ], f"pattern={pattern}"
            assert freq is not None and freq.state == "3100", f"freq={freq}"
            assert sens is not None and float(sens.state) == 6.0, f"sens={sens}"

            # Upgrading removes the sensors for retired patterns
            reg = er.async_get(hass)
            prefix = reg.async_get("binary_sensor.earshot_a1b2_doorbell").unique_id.removesuffix("doorbell")
            for key in ("glass_break", "dog_bark"):
                reg.async_get_or_create("binary_sensor", "minaptic", f"{prefix}{key}", config_entry=es_entry)
            assert await hass.config_entries.async_reload(es_entry.entry_id)
            await hass.async_block_till_done()
            for key in ("glass_break", "dog_bark"):
                assert reg.async_get_entity_id("binary_sensor", "minaptic", f"{prefix}{key}") is None, key
            assert hass.states.get("binary_sensor.earshot_a1b2_doorbell").state == "on"

            # Exercise EarShot service calls
            await hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": "number.earshot_a1b2_sensitivity", "value": 9},
                blocking=True,
            )
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": "button.earshot_a1b2_clear_alarms"},
                blocking=True,
            )
            await hass.async_block_till_done()
            assert float(hass.states.get("number.earshot_a1b2_sensitivity").state) == 9.0
            assert hass.states.get("binary_sensor.earshot_a1b2_doorbell").state == "off"
            print("[PASS] EarShot entities & service calls verified")

            # Unload both entries cleanly
            assert await hass.config_entries.async_unload(pl_entry.entry_id)
            assert await hass.config_entries.async_unload(es_entry.entry_id)
            print("[PASS] Clean unload verified for both PilotLight and EarShot")
        finally:
            await hass.async_stop()
            pl_srv.close()
            es_srv.close()


if __name__ == "__main__":
    asyncio.run(run_test())
