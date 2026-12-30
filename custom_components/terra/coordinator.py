"""Poll a Terra Station once per update for all entities."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    Birdnet,
    Overview,
    PortalObject,
    TerraAuthError,
    TerraClient,
    TerraError,
)
from .const import (
    BIRDNET_ENDPOINT,
    DOMAIN,
    WRONG_STATION,
    minimum_confidence,
    wrong_station_issue,
)
from .inky import InkyBirdClient, Portrait

type TerraConfigEntry = ConfigEntry[TerraCoordinator]

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class StationData:
    """The overview and optional telemetry from one poll."""

    overview: Overview
    telemetry: dict[str, PortalObject]
    birdnet: Birdnet | None
    inky_portrait: Portrait | None = None

    @property
    def available_endpoints(self) -> set[str]:
        """Return the optional endpoints that supplied usable data."""
        endpoints = set(self.telemetry)
        if self.birdnet is not None:
            endpoints.add(BIRDNET_ENDPOINT)
        return endpoints


class TerraCoordinator(DataUpdateCoordinator[StationData]):
    """Maintain the latest overview and telemetry."""

    config_entry: TerraConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TerraConfigEntry,
        client: TerraClient,
        inky: InkyBirdClient | None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Terra Station",
            update_interval=timedelta(seconds=30),
        )
        self._client = client
        self.inky = inky

    async def _async_update_data(self) -> StationData:
        try:
            overview = await self._client.async_overview()
        except TerraAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except TerraError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="portal_unavailable",
                translation_placeholders={"error": str(err)},
            ) from err
        issue_id = wrong_station_issue(self.config_entry.entry_id)
        if overview.station_id != self.config_entry.unique_id:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=WRONG_STATION,
            )
            raise UpdateFailed(translation_domain=DOMAIN, translation_key=WRONG_STATION)
        ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        telemetry, birdnet = await asyncio.gather(
            self._client.async_telemetry(),
            self._client.async_birdnet(minimum_confidence(self.config_entry.options)),
        )
        portrait = None
        if self.inky and birdnet and birdnet.latest_scientific_name:
            portrait = await self.inky.async_find_portrait(
                birdnet.latest_scientific_name
            )
        data = StationData(overview, telemetry, birdnet, portrait)
        if self.data is not None:
            previous = self.data.available_endpoints
            current = data.available_endpoints
            if unavailable := previous - current:
                _LOGGER.info(
                    "Terra Station endpoints unavailable: %s",
                    ", ".join(sorted(unavailable)),
                )
            if recovered := current - previous:
                _LOGGER.info(
                    "Terra Station endpoints recovered: %s",
                    ", ".join(sorted(recovered)),
                )
        return data
