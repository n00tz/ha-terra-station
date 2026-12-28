"""Sensors backed by the local portal overview."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Overview
from .const import CONF_PORTAL_URL, DOMAIN
from .coordinator import TerraConfigEntry, TerraCoordinator


@dataclass(frozen=True, kw_only=True)
class TerraSensorDescription(SensorEntityDescription):
    """Describe how a sensor reads the overview."""

    value: Callable[[Overview], str | datetime | None]


SENSORS = (
    TerraSensorDescription(
        key="health", translation_key="health", value=lambda data: data.health
    ),
    TerraSensorDescription(
        key="latest_bird",
        translation_key="latest_bird",
        value=lambda data: data.latest_bird,
    ),
    TerraSensorDescription(
        key="latest_bird_at",
        translation_key="latest_bird_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda data: data.latest_bird_at,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the overview sensors."""
    async_add_entities(
        TerraSensor(entry.runtime_data, description, entry.data[CONF_PORTAL_URL])
        for description in SENSORS
    )


class TerraSensor(CoordinatorEntity[TerraCoordinator], SensorEntity):
    """An overview value associated with a Terra Station device."""

    _attr_has_entity_name = True
    entity_description: TerraSensorDescription

    def __init__(
        self,
        coordinator: TerraCoordinator,
        description: TerraSensorDescription,
        portal_url: str,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        data = coordinator.data
        self._attr_unique_id = f"{data.station_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data.station_id)},
            name=data.name,
            model="Terra Station",
            sw_version=data.firmware,
            configuration_url=portal_url,
        )

    @property
    def native_value(self) -> str | datetime | None:
        """Return the latest value."""
        return self.entity_description.value(self.coordinator.data)
