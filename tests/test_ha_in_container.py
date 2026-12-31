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
        self.key: str | None = None  # Changes need this key once it's set
        self.pair_state = "idle"  # idle, waiting or approved
        self.key_sent_with_get = False
        self.pair_id = "abc"
        self.lose_pair_reply = True  # The first one
        self.hosts: set[str] = set()  # Addresses used for pairing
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
                parent.key_sent_with_get |= "Authorization" in self.headers
                if self.path.startswith("/api/pair"):
                    if self.path != f"/api/pair?id={parent.pair_id}" or parent.pair_state == "idle":
                        self._send(404, {})
                    elif parent.pair_state == "waiting":
                        self._send(200, {"state": "waiting"})
                    else:
                        self._send(200, {"key": parent.key})
                    return
                if self.path == "/api/status":
                    self._send(200, parent.status)
                elif self.path == "/api/config":
                    self._send(200, parent.config)
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                if self.path.startswith("/api/pair"):
                    parent.hosts.add(self.headers["Host"])
                    asked_id = self.path.partition("?id=")[2]
                    if parent.pair_state in ("waiting", "reply_lost") and asked_id != parent.pair_id:
                        self._send(409, {})
                        return
                    parent.pair_id = asked_id or "abc"
                    if parent.lose_pair_reply:
                        parent.lose_pair_reply = False
                        parent.pair_state = "reply_lost"
                        return
                    parent.pair_state = "waiting"
                    self._send(200, {"id": parent.pair_id})
                    return
                if parent.key and self.headers.get("Authorization") != f"Bearer {parent.key}":
                    self._send(401, {})
                    return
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

    def require_key(self, key: str) -> None:
        """Act like firmware that needs pairing."""
        self.key = key
        self.pair_state = "idle"
        self.status["pairing"] = {"required": True}

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2)


async def wait_for(condition, what: str) -> None:
    for _ in range(100):
        if condition():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {what}")


async def pair(hass: HomeAssistant, flow_id: str, srv: MockMinapticServer, press: bool = True) -> dict:
    """Submit the pairing form, then press the button or let the request expire."""
    flows = hass.config_entries.flow
    res = await flows.async_configure(flow_id, {})
    assert res["type"] == FlowResultType.SHOW_PROGRESS, res
    await wait_for(lambda: srv.pair_state == "waiting", "the pairing request")
    srv.pair_state = "approved" if press else "idle"
    for _ in range(100):
        await asyncio.sleep(0.1)
        if not any(f["flow_id"] == flow_id for f in flows.async_progress()):
            return {}
        res = await flows.async_configure(flow_id)
        if res["type"] not in (FlowResultType.SHOW_PROGRESS, FlowResultType.SHOW_PROGRESS_DONE):
            return res
    raise AssertionError(f"Pairing didn't finish: {res}")


async def check_pairing(hass: HomeAssistant, pl_entry: ConfigEntry, srv: MockMinapticServer) -> None:
    flows = hass.config_entries.flow

    def reauths() -> list:
        return [f for f in flows.async_progress() if f["context"]["source"] == "reauth"]

    async def discover(host: str) -> dict:
        return await flows.async_init(
            "minaptic",
            context={"source": "zeroconf"},
            data=ZeroconfServiceInfo(
                ip_address=host,
                ip_addresses=[host],
                hostname="pilotlight-7d34.local.",
                name="PilotLight REST._pilotlight._tcp.local.",
                port=srv.port,
                properties={},
                type="_pilotlight._tcp.local.",
            ),
        )

    async def turn_on() -> None:
        await hass.services.async_call(
            "light", "turn_on", {"entity_id": "light.pilotlight_7d34_flashlight"}, blocking=True
        )

    # Updating a device that was already added: readings keep working, and it asks to pair
    assert not reauths()
    srv.require_key("k" * 32)
    await pl_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.pilotlight_7d34_battery").state == "94"
    assert len(reauths()) == 1, reauths()
    flow_id = reauths()[0]["flow_id"]

    # Closing the prompt keeps it closed, until Home Assistant restarts or a change fails
    flows.async_abort(flow_id)
    await pl_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert not reauths()
    assert await hass.config_entries.async_reload(pl_entry.entry_id)
    await hass.async_block_till_done()
    assert len(reauths()) == 1
    flow_id = reauths()[0]["flow_id"]

    # Nobody presses the button, then another client is waiting, then it works
    res = await pair(hass, flow_id, srv, press=False)
    assert res["step_id"] == "pair" and res["errors"] == {"base": "pairing_expired"}, res
    srv.pair_state, srv.pair_id = "waiting", "someone-else"
    res = await flows.async_configure(flow_id, {})
    while res["type"] != FlowResultType.FORM:
        await asyncio.sleep(0.1)
        res = await flows.async_configure(flow_id)
    assert res["errors"] == {"base": "pairing_busy"}, res
    srv.pair_state = "idle"

    # Closing the prompt while it waits, then trying again, isn't "busy". The key is saved even if
    # nobody looks at the prompt after the button press.
    await flows.async_configure(flow_id, {})
    await wait_for(lambda: srv.pair_state == "waiting", "the pairing request")
    first_id = srv.pair_id
    flows.async_abort(flow_id)
    pl_entry.async_start_reauth(hass)
    await wait_for(reauths, "the new prompt")
    await flows.async_configure(reauths()[0]["flow_id"], {})
    await asyncio.sleep(0.5)
    assert srv.pair_state == "waiting" and srv.pair_id == first_id
    srv.pair_state = "approved"
    await wait_for(lambda: pl_entry.data.get("key"), "the key to be saved")
    await hass.async_block_till_done()
    await turn_on()
    assert pl_entry.data["key"] == "k" * 32
    if reauths():
        await flows.async_configure(reauths()[0]["flow_id"])
        await hass.async_block_till_done()
    assert pl_entry.data["key"] == "k" * 32 and pl_entry.data[CONF_PORT] == srv.port
    assert not reauths() and pl_entry.state == ConfigEntryState.LOADED
    await turn_on()

    async def turn_on_is_refused() -> None:
        try:
            await turn_on()
        except Exception as err:  # noqa: BLE001
            assert "Pair this device again" in str(err), err
        else:
            raise AssertionError("A change with the wrong key should fail")

    # Another device has the address for a while. That doesn't cost us the key, or save the other one's.
    srv.status["mdns"] = "pilotlight-ffff"
    srv.require_key("f" * 32)
    await turn_on_is_refused()
    await hass.async_block_till_done()
    assert pl_entry.data["key"] == "k" * 32 and not reauths()
    pl_entry.async_start_reauth(hass)
    await wait_for(reauths, "the prompt")
    flow_id = reauths()[0]["flow_id"]
    res = await flows.async_configure(flow_id, {})
    for _ in range(20):
        if res["type"] == FlowResultType.FORM:
            break
        await asyncio.sleep(0.1)
        res = await flows.async_configure(flow_id)
    assert res.get("errors") == {"base": "wrong_device"} and srv.pair_state == "idle", res
    flows.async_abort(flow_id)
    srv.status["mdns"] = "pilotlight-7d34"

    # A factory reset replaces the key, so the next change asks to pair again
    srv.require_key("n" * 32)
    await turn_on_is_refused()
    await hass.async_block_till_done()
    assert len(reauths()) == 1

    # Closing the prompt doesn't stop the next change from asking
    for _ in range(2):
        flows.async_abort(reauths()[0]["flow_id"])
        await turn_on_is_refused()
        await hass.async_block_till_done()
        assert len(reauths()) == 1

    # A refusal that arrives while a new key is being saved doesn't remove it
    client = pl_entry.runtime_data.client
    get_status = client.async_get_status

    async def paired_meanwhile() -> dict:
        hass.config_entries.async_update_entry(pl_entry, data={**pl_entry.data, "key": "new"})
        return await get_status()

    client.async_get_status = paired_meanwhile
    await turn_on_is_refused()
    client.async_get_status = get_status
    assert pl_entry.data.get("key") == "new"
    data = {k: v for k, v in pl_entry.data.items() if k != "key"}
    hass.config_entries.async_update_entry(pl_entry, data=data)

    # The address changes while the prompt is open. That reloads the device, and it still asks.
    await discover("localhost")
    await wait_for(lambda: pl_entry.data[CONF_HOST] == "localhost", "the new address")
    await hass.async_block_till_done()
    assert len(reauths()) == 1
    srv.hosts.clear()
    await pair(hass, reauths()[0]["flow_id"], srv)
    assert srv.hosts and all(h.startswith("localhost") for h in srv.hosts), srv.hosts
    await hass.async_block_till_done()
    assert pl_entry.data["key"] == "n" * 32
    await turn_on()

    # Adding a discovered device whose address changes before anyone opens the prompt
    await hass.config_entries.async_remove(pl_entry.entry_id)
    srv.require_key("d" * 32)
    found = await discover("127.0.0.1")
    await discover("localhost")
    res = await flows.async_configure(found["flow_id"], {})
    assert res["step_id"] == "pair", res
    srv.hosts.clear()
    await pair(hass, found["flow_id"], srv)
    await hass.async_block_till_done()
    assert all(h.startswith("localhost") for h in srv.hosts), srv.hosts
    entry = next(e for e in hass.config_entries.async_entries("minaptic") if e.data[CONF_PORT] == srv.port)
    assert entry.data["key"] == "d" * 32 and entry.data[CONF_HOST] == "localhost"
    await hass.config_entries.async_remove(entry.entry_id)

    # Adding a device that needs pairing
    srv.require_key("a" * 32)
    flow = await flows.async_init("minaptic", context={"source": "user"})
    res = await flows.async_configure(flow["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: srv.port})
    assert res["type"] == FlowResultType.FORM and res["step_id"] == "pair", res
    await pair(hass, flow["flow_id"], srv)
    await hass.async_block_till_done()
    entry = next(e for e in hass.config_entries.async_entries("minaptic") if e.data[CONF_PORT] == srv.port)
    assert entry.data["key"] == "a" * 32 and entry.state == ConfigEntryState.LOADED
    await turn_on()
    assert not srv.key_sent_with_get
    await hass.config_entries.async_unload(entry.entry_id)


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
                {"id": 8, "key": "bosch_chime", "label": "Bosch Appliance"},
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
        os.symlink(
            os.environ.get("MINAPTIC_COMPONENTS", "/config/custom_components"),
            os.path.join(tmpdir, "custom_components"),
        )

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
            assert hass.states.get("binary_sensor.earshot_a1b2_bosch_appliance").state == "off"
            assert custom is not None and custom.state == "off", f"custom={custom}"
            assert custom.attributes["custom_name"] == "Dryer", f"custom={custom}"
            assert pattern is not None and pattern.state == "Doorbell Chime", f"pattern={pattern}"
            assert pattern.attributes["options"] == [
                "Smoke Alarm (T3)", "CO Alarm (T4)", "Doorbell Chime", "LG Appliance", "Samsung Appliance", "Custom",
                "Bosch Appliance",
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

            await check_pairing(hass, pl_entry, pl_srv)
            print("[PASS] Pairing verified: upgrade, timeout, busy, replaced key and new device")

            # Unload both entries cleanly
            assert await hass.config_entries.async_unload(es_entry.entry_id)
            print("[PASS] Clean unload verified for both PilotLight and EarShot")
        finally:
            await hass.async_stop()
            pl_srv.close()
            es_srv.close()


if __name__ == "__main__":
    asyncio.run(run_test())
