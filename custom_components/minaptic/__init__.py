"""The Minaptic integration for Home Assistant (PilotLight & EarShot)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MinapticApiClient, MinapticApiError, is_device
from .const import (
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    CONF_KEY,
    DEFAULT_PORT,
    DEVICE_TYPE_PILOTLIGHT,
    PLATFORMS,
)
from .coordinator import MinapticCoordinator

type MinapticConfigEntry = ConfigEntry[MinapticCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: MinapticConfigEntry) -> bool:
    """Set up a Minaptic device from a config entry."""
    session = async_get_clientsession(hass)

    async def _pair_again(refused_key: str | None) -> None:
        try:
            status = await client.async_get_status()
        except MinapticApiError:
            return
        if not is_device(status, entry.unique_id):
            return  # Another device has the address, so our key may still be good
        if entry.data.get(CONF_KEY) != refused_key:
            return  # Paired again meanwhile
        # Without the old key, a reload asks to pair again too
        data = {k: v for k, v in entry.data.items() if k != CONF_KEY}
        hass.config_entries.async_update_entry(entry, data=data)
        client.set_key(None)
        entry.async_start_reauth(hass)

    client = MinapticApiClient(
        session=session,
        host=entry.data[CONF_HOST],
        port=entry.data.get(CONF_PORT, DEFAULT_PORT),
        key=entry.data.get(CONF_KEY),
        on_not_paired=_pair_again,
    )
    coordinator = MinapticCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,
        device_type=entry.data.get(CONF_DEVICE_TYPE, DEVICE_TYPE_PILOTLIGHT),
        device_name=entry.data.get(CONF_DEVICE_NAME, entry.title),
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MinapticConfigEntry) -> bool:
    """Unload a Minaptic config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
