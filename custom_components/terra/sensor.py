"""Sensors backed by the local portal."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfLength,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_PORTAL_URL, DOMAIN
from .coordinator import StationData, TerraConfigEntry, TerraCoordinator

type SensorValue = str | int | float | datetime | None


@dataclass(frozen=True, kw_only=True)
class TerraSensorDescription(SensorEntityDescription):
    """Describe how a sensor reads the station."""

    value: Callable[[StationData], SensorValue]
    endpoint: str | None = None


def _telemetry(
    key: str,
    endpoint: str,
    path: str,
    *,
    numeric: bool = True,
    unit: str | None = None,
    device_class: SensorDeviceClass | None = None,
    state_class: SensorStateClass | None = None,
) -> TerraSensorDescription:
    parts = path.split(".")

    def value(data: StationData) -> SensorValue:
        field: object = data.telemetry.get(endpoint)
        for part in parts:
            if not isinstance(field, dict):
                return None
            field = field.get(part)
        if not numeric:
            return field if isinstance(field, str) else None
        if type(field) is int or (type(field) is float and math.isfinite(field)):
            return field
        return None

    return TerraSensorDescription(
        key=key,
        translation_key=key,
        endpoint=endpoint,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=unit,
        device_class=device_class,
        state_class=state_class,
        value=value,
    )


MEASUREMENT = SensorStateClass.MEASUREMENT


SENSORS = (
    TerraSensorDescription(
        key="health", translation_key="health", value=lambda data: data.overview.health
    ),
    TerraSensorDescription(
        key="latest_bird",
        translation_key="latest_bird",
        value=lambda data: data.overview.latest_bird,
    ),
    TerraSensorDescription(
        key="latest_bird_at",
        translation_key="latest_bird_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda data: data.overview.latest_bird_at,
    ),
    _telemetry("hardware_status", "hardware", "state", numeric=False),
    _telemetry(
        "cpu_temperature",
        "hardware",
        "current.temperatureC",
        unit=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "cpu_usage",
        "hardware",
        "current.cpuPercent",
        unit=PERCENTAGE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "memory_usage",
        "hardware",
        "current.memoryPercent",
        unit=PERCENTAGE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "uptime",
        "hardware",
        "current.uptimeSeconds",
        unit=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
    ),
    _telemetry("storage_status", "storage", "volume.state", numeric=False),
    _telemetry(
        "storage_free",
        "storage",
        "volume.freeBytes",
        unit=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "storage_used",
        "storage",
        "volume.usedBytes",
        unit=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=MEASUREMENT,
    ),
    _telemetry("audio_status", "audio", "state", numeric=False),
    _telemetry(
        "left_audio_level",
        "audio",
        "current.leftRmsDbfs",
        unit="dBFS",
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "right_audio_level",
        "audio",
        "current.rightRmsDbfs",
        unit="dBFS",
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "audio_clipping",
        "audio",
        "current.clippingPercent",
        unit=PERCENTAGE,
        state_class=MEASUREMENT,
    ),
    _telemetry("gps_status", "gps", "state", numeric=False),
    _telemetry("gps_satellites", "gps", "current.satellites", state_class=MEASUREMENT),
    _telemetry(
        "gps_altitude",
        "gps",
        "current.altitudeMeters",
        unit=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "gps_accuracy",
        "gps",
        "current.horizontalAccuracyMeters",
        unit=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=MEASUREMENT,
    ),
    _telemetry("radio_24_status", "radio", "receivers.radio24.state", numeric=False),
    _telemetry("radio_24_frames", "radio", "receivers.radio24.validFrames"),
    _telemetry("radio_434_status", "radio", "receivers.radio434.state", numeric=False),
    _telemetry("radio_434_frames", "radio", "receivers.radio434.validFrames"),
    _telemetry("network_status", "network", "state", numeric=False),
    _telemetry("internet_status", "network", "reachability.internet", numeric=False),
    _telemetry(
        "wifi_signal",
        "network",
        "wifi.signalDbm",
        unit=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "wifi_link_speed",
        "network",
        "wifi.linkMbps",
        unit=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=MEASUREMENT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerraConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the station sensors."""
    async_add_entities(
        TerraSensor(entry.runtime_data, description, entry.data[CONF_PORTAL_URL])
        for description in SENSORS
    )


class TerraSensor(CoordinatorEntity[TerraCoordinator], SensorEntity):
    """A read-only value associated with a Terra Station device."""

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
        data = coordinator.data.overview
        self._attr_unique_id = f"{data.station_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data.station_id)},
            name=data.name,
            model="Terra Station",
            sw_version=data.firmware,
            configuration_url=portal_url,
        )

    @property
    def available(self) -> bool:
        """Keep optional endpoint failures local to their sensors."""
        endpoint = self.entity_description.endpoint
        return super().available and (
            endpoint is None or endpoint in self.coordinator.data.telemetry
        )

    @property
    def native_value(self) -> SensorValue:
        """Return the latest value."""
        return self.entity_description.value(self.coordinator.data)
