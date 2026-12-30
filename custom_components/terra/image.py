"""Expose the latest approved Inky Bird portrait through Home Assistant."""

from datetime import datetime
from typing import cast

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Birdnet
from .const import CONF_PORTAL_URL, TerraPortalData
from .coordinator import TerraConfigEntry, TerraCoordinator
from .entity import TerraEntity
from .inky import InkyBirdClient, Portrait


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the optional image entity."""
    data = cast(TerraPortalData, entry.data)
    client = cast(InkyBirdClient, entry.runtime_data.inky)
    async_add_entities(
        [TerraBirdImage(hass, entry.runtime_data, data[CONF_PORTAL_URL], client)]
    )


class TerraBirdImage(TerraEntity, ImageEntity):
    """Serve the matching plate on demand without storing artwork."""

    _attr_translation_key = "latest_bird_illustration"
    _attr_content_type = "image/png"
    _attr_attribution = "Illustration by Inky Bird (Henry Sowell / veteranbv)"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: TerraCoordinator,
        portal_url: str,
        client: InkyBirdClient,
    ) -> None:
        TerraEntity.__init__(self, coordinator, self._attr_translation_key, portal_url)
        ImageEntity.__init__(self, hass)
        self._inky = client

    @property
    def available(self) -> bool:
        """Show artwork only when the latest detection has a matching portrait."""
        return super().available and self.coordinator.data.inky_portrait is not None

    @property
    def image_last_updated(self) -> datetime | None:
        """Use the matching detection's timestamp as the image state."""
        if not self.available:
            return None
        birdnet = cast(Birdnet, self.coordinator.data.birdnet)
        return birdnet.latest_bird_at

    async def async_image(self) -> bytes | None:
        """Fetch the current portrait through the configured private connection."""
        if not self.available:
            return None
        portrait = cast(Portrait, self.coordinator.data.inky_portrait)
        image = await self._inky.async_read_portrait(portrait)
        if self.available and self.coordinator.data.inky_portrait == portrait:
            return image
        return None
