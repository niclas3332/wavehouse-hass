"""wavehouse: control the shared player of a wavehouse user."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_URL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WavehouseAuthError, WavehouseClient, WavehouseConnectionError, WavehouseError
from .const import CONF_KEY
from .hub import WavehouseHub

PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER, Platform.SWITCH]

type WavehouseConfigEntry = ConfigEntry[WavehouseHub]


async def async_setup_entry(hass: HomeAssistant, entry: WavehouseConfigEntry) -> bool:
    """Set up one wavehouse user."""
    client = WavehouseClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_KEY])
    hub = WavehouseHub(hass, entry, client)
    try:
        await hub.start()
    except WavehouseAuthError as err:
        raise ConfigEntryAuthFailed("the API key no longer works") from err
    except (WavehouseConnectionError, WavehouseError) as err:
        raise ConfigEntryNotReady(f"wavehouse cannot be reached: {err}") from err
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WavehouseConfigEntry) -> bool:
    """Unload one wavehouse user."""
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.stop()
    return ok
