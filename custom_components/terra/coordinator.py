"""Poll a Terra Station once per update for all entities."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Birdnet, Overview, TerraAuthError, TerraClient, TerraError
from .const import CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE

type TerraConfigEntry = ConfigEntry[TerraCoordinator]


@dataclass(frozen=True)
class StationData:
    """The overview and optional telemetry from one poll."""

    overview: Overview
    telemetry: dict[str, dict[str, Any]]
    birdnet: Birdnet | None


class TerraCoordinator(DataUpdateCoordinator[StationData]):
    """Maintain the latest overview and telemetry."""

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

    async def _async_update_data(self) -> StationData:
        try:
            overview = await self._client.async_overview()
        except TerraAuthError as err:
            raise ConfigEntryAuthFailed from err
        except TerraError as err:
            raise UpdateFailed(str(err)) from err
        if overview.station_id != self.config_entry.unique_id:
            raise UpdateFailed("The portal URL returned a different Terra Station")
        telemetry, birdnet = await asyncio.gather(
            self._client.async_telemetry(),
            self._client.async_birdnet(
                self.config_entry.options.get(
                    CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE
                )
            ),
        )
        return StationData(overview, telemetry, birdnet)
