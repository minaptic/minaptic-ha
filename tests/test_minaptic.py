"""Tests for the Minaptic Home Assistant API client and device detection."""

from __future__ import annotations

import asyncio
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
from pathlib import Path
import sys
import threading
import types

import aiohttp
import pytest

# Load const.py and api.py directly without requiring homeassistant installed in the host venv.
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "minaptic"


def _load_modules():
    ha_mod = types.ModuleType("homeassistant")
    ha_const = types.ModuleType("homeassistant.const")

    class _Platform:
        LIGHT = "light"
        BINARY_SENSOR = "binary_sensor"
        SENSOR = "sensor"
        SELECT = "select"
        NUMBER = "number"
        BUTTON = "button"

    ha_const.Platform = _Platform
    sys.modules.setdefault("homeassistant", ha_mod)
    sys.modules.setdefault("homeassistant.const", ha_const)

    pkg = types.ModuleType("minaptic_pkg")
    pkg.__path__ = [str(ROOT)]
    sys.modules["minaptic_pkg"] = pkg

    const_spec = importlib.util.spec_from_file_location("minaptic_pkg.const", ROOT / "const.py")
    const_mod = importlib.util.module_from_spec(const_spec)
    sys.modules["minaptic_pkg.const"] = const_mod
    const_spec.loader.exec_module(const_mod)

    api_spec = importlib.util.spec_from_file_location("minaptic_pkg.api", ROOT / "api.py")
    api_mod = importlib.util.module_from_spec(api_spec)
    sys.modules["minaptic_pkg.api"] = api_mod
    api_spec.loader.exec_module(api_mod)
    return const_mod, api_mod


CONST, API = _load_modules()


class _MockDeviceServer:
    def __init__(self, status_payload: dict, config_payload: dict | None = None) -> None:
        self.status_payload = dict(status_payload)
        self.config_payload = dict(config_payload or {})
        self.requests: list[tuple[str, str, dict | None]] = []

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, data: dict) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parent.requests.append(("GET", self.path, None))
                if self.path == "/api/status":
                    self._send(200, parent.status_payload)
                elif self.path == "/api/config":
                    self._send(200, parent.config_payload)
                elif self.path == "/api/custom":
                    self._send(200, {"schema": "earshot.plugin.v1", **(parent.status_payload.get("custom") or {})})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                parent.requests.append(("POST", self.path, body))
                if self.path == "/api/control":
                    if "rgb_on" in body:
                        parent.status_payload["rgb_on"] = body["rgb_on"]
                    if "rgb_level" in body:
                        parent.status_payload["rgb_level"] = body["rgb_level"]
                    if "torch_on" in body:
                        parent.status_payload["torch_on"] = body["torch_on"]
                    if "light_mode" in body:
                        parent.status_payload["light_mode"] = body["light_mode"]
                    self._send(200, {"ok": True})
                elif self.path == "/api/config":
                    if "sensitivity" in body:
                        parent.status_payload["sensitivity"] = body["sensitivity"]
                    self._send(200, {"ok": True})
                elif self.path == "/api/pattern":
                    if "pattern" in body:
                        parent.status_payload["active_pattern"] = body["pattern"]
                    self._send(200, {"ok": True, "active_pattern": parent.status_payload.get("active_pattern")})
                elif self.path == "/api/custom":
                    if body.get("delete"):
                        parent.status_payload["custom"] = {"configured": False, "profile": "melody", "name": "Custom"}
                    else:
                        parent.status_payload["custom"] = {"configured": True, **body}
                    self._send(200, {"ok": True, "custom": parent.status_payload.get("custom")})
                elif self.path in ("/api/clear_alert", "/api/clear_alarms", "/api/learn", "/api/mode", "/api/recovery"):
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


def test_pilotlight_client_and_detection() -> None:
    srv = _MockDeviceServer(
        status_payload={
            "radio_mode": "wifi",
            "mains_online": True,
            "battery_mv": 4120,
            "battery_pct": 95,
            "lux": 12.4,
            "motion": False,
            "light_mode": 0,
            "torch_on": False,
            "torch_level": 100,
            "rgb_on": True,
            "rgb_level": 40,
            "rgb_r": 255,
            "rgb_g": 165,
            "rgb_b": 64,
            "wifi_connected": True,
            "ssid": "HomeNet",
            "ip": "127.0.0.1",
            "mdns": "pilotlight-7d34",
            "version": "0.1.0",
        },
        config_payload={"auto_mode": 3, "nl_enabled": True},
    )
    try:
        async def run():
            async with aiohttp.ClientSession() as session:
                client = API.MinapticApiClient(session, "127.0.0.1", srv.port)
                st = await client.async_get_status()
                assert API.detect_device_type(st) == CONST.DEVICE_TYPE_PILOTLIGHT
                assert st["battery_pct"] == 95

                cfg = await client.async_get_config()
                assert cfg["auto_mode"] == 3

                await client.async_set_control({"rgb_on": True, "rgb_level": 75, "r": 255, "g": 80, "b": 0})
                await client.async_set_control({"torch_on": True})
                await client.async_set_control({"light_mode": 2})
                await client.async_switch_radio_mode("zigbee")

                st2 = await client.async_get_status()
                assert st2["rgb_level"] == 75
                assert st2["torch_on"] is True
                assert st2["light_mode"] == 2

        asyncio.run(run())
        assert ("POST", "/api/mode", {"radio_mode": "zigbee"}) in srv.requests
    finally:
        srv.close()


def test_earshot_client_and_detection() -> None:
    srv = _MockDeviceServer(
        status_payload={
            "device_type": "earshot",
            "fw_version": "0f431cf",
            "radio_mode": "wifi",
            "wifi_connected": True,
            "ap_active": False,
            "ssid": "HomeNet",
            "ap_ssid": "",
            "ip": "127.0.0.1",
            "mdns": "earshot-1234",
            "mic_ready": True,
            "active_pattern": "doorbell",
            "active_pattern_id": 2,
            "active_pattern_label": "Doorbell Chime",
            "triggered": True,
            "trigger_count": 4,
            "learning": False,
            "last_freq_hz": 2400,
            "last_snr_db": 19.2,
            "noise_floor_dbfs": -73.0,
            "sensitivity": 6,
            "custom": {
                "configured": True,
                "profile": "melody",
                "name": "Dryer",
                "target_hz": 3100,
                "min_pulse_ms": 100,
                "note_count": 2,
                "notes": [{"hz": 3100, "dur_ms": 160, "gap_ms": 0}],
            },
            "profiles": [
                {"key": "melody", "label": "Appliance Melody / Chime", "learn_supported": True},
                {"key": "cadence", "label": "Repeating Beep / Alarm", "learn_supported": True},
            ],
            "patterns": [
                {"id": 0, "key": "smoke", "label": "Smoke Alarm (T3)", "is_alarm": True, "is_tonal": True, "available": True},
                {"id": 2, "key": "doorbell", "label": "Doorbell Chime", "is_alarm": False, "is_tonal": True, "available": True},
                {"id": 7, "key": "custom", "label": "Dryer", "is_alarm": False, "is_tonal": True, "available": True},
            ],
        }
    )
    try:
        async def run():
            async with aiohttp.ClientSession() as session:
                client = API.MinapticApiClient(session, "127.0.0.1", srv.port)
                st = await client.async_get_status()
                assert API.detect_device_type(st) == CONST.DEVICE_TYPE_EARSHOT
                assert st["active_pattern"] == "doorbell"
                assert st["triggered"] is True
                assert st["custom"]["name"] == "Dryer"

                await client.async_set_pattern("smoke")
                await client.async_set_sensitivity(8)
                await client.async_clear_alarms()
                await client.async_start_learn("Leak Puck", profile="cadence")
                await client.async_cancel_learn()

                exported = await client.async_get_custom()
                assert exported["schema"] == "earshot.plugin.v1"
                assert exported["name"] == "Dryer"

                await client.async_import_custom(
                    {"profile": "cadence", "name": "Leak Puck", "target_hz": 2400, "cadence": {"on_ms": 180, "off_ms": 200, "pulses": 3}},
                    activate=True,
                )
                await client.async_clear_custom()
                await client.async_switch_radio_mode("zigbee")

                st2 = await client.async_get_status()
                assert st2["sensitivity"] == 8
                assert st2["active_pattern"] == "smoke"

        asyncio.run(run())
        assert ("POST", "/api/pattern", {"pattern": "smoke"}) in srv.requests
        assert ("POST", "/api/clear_alert", {}) in srv.requests
        assert ("POST", "/api/learn", {"profile": "cadence", "name": "Leak Puck"}) in srv.requests
        assert ("POST", "/api/custom", {"delete": True}) in srv.requests
        assert ("POST", "/api/mode", {"radio_mode": "zigbee"}) in srv.requests
    finally:
        srv.close()


def test_manifest_and_translations_valid_json() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert manifest["domain"] == "minaptic"
    assert "_pilotlight._tcp.local." in manifest["zeroconf"]
    assert "_earshot._tcp.local." in manifest["zeroconf"]

    strings = json.loads((ROOT / "strings.json").read_text())
    en = json.loads((ROOT / "translations" / "en.json").read_text())
    assert strings == en
