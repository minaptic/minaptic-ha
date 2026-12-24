"""Async HTTP API client for Minaptic PilotLight and EarShot devices."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from .const import DEFAULT_PORT, DEVICE_TYPE_EARSHOT, DEVICE_TYPE_PILOTLIGHT


class MinapticApiError(Exception):
    """Base error for Minaptic API communication."""


class MinapticConnectionError(MinapticApiError):
    """Raised when a device cannot be reached."""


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
    ) -> None:
        self._session = session
        clean_host = host.strip().removeprefix("http://").removeprefix("https://").rstrip("/")
        if ":" in clean_host and not clean_host.startswith("["):
            self._base_url = f"http://{clean_host}"
        elif port == DEFAULT_PORT:
            self._base_url = f"http://{clean_host}"
        else:
            self._base_url = f"http://{clean_host}:{port}"
        self._timeout = aiohttp.ClientTimeout(total=timeout)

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
        try:
            async with self._session.request(
                method,
                url,
                json=payload,
                timeout=self._timeout,
                headers={"Accept": "application/json"},
            ) as resp:
                if resp.status < 200 or resp.status >= 300:
                    text = await resp.text()
                    raise MinapticApiError(f"HTTP {resp.status} for {path}: {text}")
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise MinapticConnectionError(f"Error communicating with {url}: {err}") from err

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
