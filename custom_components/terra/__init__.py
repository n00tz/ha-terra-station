"""Terra Station local polling integration."""

from aiohttp import CookieJar
from homeassistant.const import CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import TerraClient, portal_origin
from .const import CONF_PORTAL_URL
from .coordinator import TerraConfigEntry, TerraCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Set up a station from a config entry."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar(unsafe=True))
    client = TerraClient(
        session, portal_origin(entry.data[CONF_PORTAL_URL]), entry.data[CONF_PASSWORD]
    )
    coordinator = TerraCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Unload a station and its entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
