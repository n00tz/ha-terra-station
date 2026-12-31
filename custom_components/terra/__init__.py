"""Terra Station local polling integration."""

from pathlib import Path
from typing import cast

from aiohttp import CookieJar, DummyCookieJar
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import TerraClient, portal_origin
from .clips import TerraClipView
from .const import (
    CONF_PORTAL_URL,
    DOMAIN,
    TerraPortalData,
    inky_url,
    wrong_station_issue,
)
from .coordinator import TerraConfigEntry, TerraCoordinator
from .inky import InkyBirdClient, controller_origin

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _platforms(coordinator: TerraCoordinator) -> list[Platform]:
    return [Platform.SENSOR, Platform.IMAGE] if coordinator.inky else [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the playback route and the optional dashboard resource once."""
    hass.http.register_view(TerraClipView(hass))
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/terra/terra-detections-card.js",
                str(Path(__file__).with_name("terra-detections-card.js")),
                cache_headers=False,
            )
        ]
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Set up a station from a config entry."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar(unsafe=True))
    data = cast(TerraPortalData, entry.data)
    client = TerraClient(
        session, portal_origin(data[CONF_PORTAL_URL]), data[CONF_PASSWORD]
    )
    inky = None
    if controller := inky_url(entry.options):
        inky = InkyBirdClient(
            async_create_clientsession(hass, cookie_jar=DummyCookieJar()),
            controller_origin(controller),
        )
    coordinator = TerraCoordinator(hass, entry, client, inky)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(coordinator))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> bool:
    """Unload a station and its entities."""
    return await hass.config_entries.async_unload_platforms(
        entry, _platforms(entry.runtime_data)
    )


async def async_remove_entry(hass: HomeAssistant, entry: TerraConfigEntry) -> None:
    """Remove repairs belonging to a deleted station entry."""
    ir.async_delete_issue(hass, DOMAIN, wrong_station_issue(entry.entry_id))
