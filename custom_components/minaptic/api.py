"""Async HTTP API client for Minaptic PilotLight and EarShot devices."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .const import DEFAULT_PORT, DEVICE_TYPE_EARSHOT, DEVICE_TYPE_PILOTLIGHT


class MinapticApiError(Exception):
    """Base error for Minaptic API communication."""


class MinapticConnectionError(MinapticApiError):
    """Raised when a device cannot be reached."""


class MinapticNotPairedError(MinapticApiError):
    """Raised when the device refuses a change because our key is missing or wrong."""


class MinapticPairingError(MinapticApiError):
    """Raised when pairing fails. The reason is an error key in strings.json."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def pairing_required(status: dict[str, Any]) -> bool:
    """Return whether the device needs a key for changes. Older firmware doesn't."""
    pairing = status.get("pairing")
    return isinstance(pairing, dict) and bool(pairing.get("required"))


def device_name(status: dict[str, Any]) -> str:
    """Return the name the device gives itself, or "" if it doesn't say."""
    return str(status.get("mdns", "")).strip().removesuffix(".local")


def is_device(status: dict[str, Any], unique_id: str | None) -> bool:
    """Return whether this status can come from the device with this unique id."""
    name = device_name(status).lower()
    if not name or not unique_id:
        return True
    # Devices that didn't say their name got an id made from their type and address
    by_address = (f"{DEVICE_TYPE_EARSHOT}_", f"{DEVICE_TYPE_PILOTLIGHT}_")
    return name == unique_id or unique_id.startswith(by_address)


def detect_device_type(status: dict[str, Any]) -> str:
    """Detect whether a /api/status payload belongs to EarShot or PilotLight."""
    raw = str(status.get("device_type", "")).lower()
    if raw == DEVICE_TYPE_EARSHOT or "mic_ready" in status or "active_pattern" in status:
        return DEVICE_TYPE_EARSHOT
    return DEVICE_TYPE_PILOTLIGHT


class MinapticApiClient:
    """HTTP client for local Minaptic devices."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = DEFAULT_PORT,
        timeout: float = 5.0,
        key: str | None = None,
        on_not_paired: Callable[[str | None], Awaitable[None]] | None = None,
    ) -> None:
        self._session = session
        self._key = key
        self._on_not_paired = on_not_paired
        clean_host = host.strip().removeprefix("http://").removeprefix("https://").rstrip("/")
        if ":" in clean_host and not clean_host.startswith("["):
            self._base_url = f"http://{clean_host}"
        elif port == DEFAULT_PORT:
            self._base_url = f"http://{clean_host}"
        else:
            self._base_url = f"http://{clean_host}:{port}"
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    def set_key(self, key: str | None) -> None:
        """Use a new key from now on."""
        self._key = key

    @property
    def base_url(self) -> str:
        """Return the normalized base URL."""
        return self._base_url

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers = {"Accept": "application/json"}
        key = self._key
        if key and method != "GET":
            headers["Authorization"] = f"Bearer {key}"
        try:
            async with self._session.request(
                method,
                url,
                json=payload,
                timeout=self._timeout,
                headers=headers,
            ) as resp:
                if resp.status == 401:
                    if self._on_not_paired:
                        await self._on_not_paired(key)
                    raise MinapticNotPairedError("Pair this device again to control it")
                if resp.status < 200 or resp.status >= 300:
                    text = await resp.text()
                    raise MinapticApiError(f"HTTP {resp.status} for {path}: {text}")
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise MinapticConnectionError(f"Error communicating with {url}: {err}") from err

    async def async_pair(
        self, request_id: str, timeout: float = 65.0, interval: float = 1.0
    ) -> str:
        """Ask to pair, wait for the button press on the device, and return the key.

        The id is 16 hex digits. Using the same one again continues the request, for example
        after a lost reply.
        """
        url = f"{self._base_url}/api/pair"
        params = {"id": request_id}
        for attempt in range(3):
            try:
                async with self._session.post(url, params=params, timeout=self._timeout) as resp:
                    status = resp.status
                break
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
                if attempt == 2:
                    raise MinapticPairingError("cannot_connect") from err
                await asyncio.sleep(interval)
        if status == 409:
            raise MinapticPairingError("pairing_busy")
        if status != 200:
            raise MinapticPairingError("cannot_connect")

        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            await asyncio.sleep(interval)
            try:
                async with self._session.get(
                    url, params=params, timeout=self._timeout
                ) as resp:
                    if resp.status == 404:
                        break
                    if resp.status == 200:
                        key = (await resp.json(content_type=None)).get("key")
                        if key:
                            return str(key)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                continue  # One lost reply doesn't end it
        raise MinapticPairingError("pairing_expired")

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch GET /api/status."""
        return await self._request("GET", "/api/status")

    async def async_get_config(self) -> dict[str, Any]:
        """Fetch GET /api/config (PilotLight)."""
        return await self._request("GET", "/api/config")

    async def async_set_control(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send POST /api/control (PilotLight)."""
        return await self._request("POST", "/api/control", payload)

    async def async_update_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send POST /api/config (PilotLight automation or EarShot sensitivity)."""
        return await self._request("POST", "/api/config", payload)

    async def async_set_pattern(self, pattern: str) -> dict[str, Any]:
        """Set EarShot active detection pattern."""
        return await self._request("POST", "/api/pattern", {"pattern": pattern})

    async def async_clear_alarms(self) -> dict[str, Any]:
        """Send POST /api/clear_alert (EarShot)."""
        return await self._request("POST", "/api/clear_alert", {})

    async def async_set_sensitivity(self, sensitivity: int) -> dict[str, Any]:
        """Set EarShot detection sensitivity (1-10)."""
        return await self._request("POST", "/api/config", {"sensitivity": int(sensitivity)})

    async def async_start_learn(
        self, name: str | None = None, profile: str = "melody"
    ) -> dict[str, Any]:
        """Start EarShot on-device custom sound learning ('melody' or 'cadence')."""
        body: dict[str, Any] = {"profile": profile}
        if name:
            body["name"] = name
        return await self._request("POST", "/api/learn", body)

    async def async_cancel_learn(self) -> dict[str, Any]:
        """Cancel EarShot learning mode."""
        return await self._request("POST", "/api/learn", {"cancel": True})

    async def async_get_custom(self) -> dict[str, Any]:
        """Export the active EarShot custom sound plugin JSON."""
        return await self._request("GET", "/api/custom")

    async def async_import_custom(
        self, plugin: dict[str, Any], activate: bool = False
    ) -> dict[str, Any]:
        """Import a melody or cadence plugin JSON into EarShot's custom slot."""
        body = dict(plugin)
        if activate:
            body["activate"] = True
        return await self._request("POST", "/api/custom", body)

    async def async_clear_custom(self) -> dict[str, Any]:
        """Clear the EarShot custom sound slot."""
        return await self._request("POST", "/api/custom", {"delete": True})

    async def async_switch_radio_mode(self, mode: str) -> dict[str, Any]:
        """Switch device between wifi and zigbee mode (reboots device)."""
        return await self._request("POST", "/api/mode", {"radio_mode": mode})

    async def async_reboot_recovery(self) -> dict[str, Any]:
        """Reboot device into factory recovery partition."""
        return await self._request("POST", "/api/recovery", {})
