"""Poll a Terra Station once per update for all entities."""

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Overview, TerraAuthError, TerraClient, TerraError

type TerraConfigEntry = ConfigEntry[TerraCoordinator]


class TerraCoordinator(DataUpdateCoordinator[Overview]):
    """Maintain the latest overview."""

    def __init__(
        self, hass: HomeAssistant, entry: TerraConfigEntry, client: TerraClient
    ) -> None:
        super().__init__(
            hass,
            logging.getLogger(__name__),
            config_entry=entry,
            name="Terra Station",
            update_interval=timedelta(seconds=30),
        )
        self._client = client

    async def _async_update_data(self) -> Overview:
        try:
            overview = await self._client.async_overview()
        except TerraAuthError as err:
            raise ConfigEntryAuthFailed from err
        except TerraError as err:
            raise UpdateFailed(str(err)) from err
        if overview.station_id != self.config_entry.unique_id:
            raise UpdateFailed("The portal URL returned a different Terra Station")
        return overview
