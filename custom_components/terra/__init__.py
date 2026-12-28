"""Terra Station local polling integration."""

from typing import cast

from aiohttp import CookieJar
from homeassistant.const import CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import TerraClient, portal_origin
from .const import CONF_PORTAL_URL, DOMAIN, TerraPortalData, wrong_station_issue
from .coordinator import TerraConfigEntry, TerraCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Set up a station from a config entry."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar(unsafe=True))
    data = cast(TerraPortalData, entry.data)
    client = TerraClient(
        session, portal_origin(data[CONF_PORTAL_URL]), data[CONF_PASSWORD]
    )
    coordinator = TerraCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Unload a station and its entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> None:
    """Remove repairs belonging to a deleted station entry."""
    ir.async_delete_issue(hass, DOMAIN, wrong_station_issue(entry.entry_id))
