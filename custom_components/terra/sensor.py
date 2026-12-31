"""Sensors backed by the local portal."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from urllib.parse import urlencode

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
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Birdnet
from .const import BIRDNET_ENDPOINT, CONF_PORTAL_URL, DETECTION_HISTORY, TerraPortalData
from .coordinator import StationData, TerraConfigEntry, TerraCoordinator
from .entity import TerraEntity

type SensorValue = str | int | float | datetime | None

PARALLEL_UPDATES = 0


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
    suggested_unit: str | None = None,
    suggested_precision: int | None = None,
    device_class: SensorDeviceClass | None = None,
    state_class: SensorStateClass | None = None,
    enabled_default: bool = True,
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
        entity_registry_enabled_default=enabled_default,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=unit,
        suggested_unit_of_measurement=suggested_unit,
        suggested_display_precision=suggested_precision,
        device_class=device_class,
        state_class=state_class,
        value=value,
    )


MEASUREMENT = SensorStateClass.MEASUREMENT


def _birdnet(
    key: str,
    value: Callable[[Birdnet], SensorValue],
    *,
    unit: str | None = None,
    device_class: SensorDeviceClass | None = None,
    category: EntityCategory | None = None,
) -> TerraSensorDescription:
    return TerraSensorDescription(
        key=key,
        translation_key=key,
        endpoint=BIRDNET_ENDPOINT,
        entity_category=category,
        native_unit_of_measurement=unit,
        device_class=device_class,
        value=lambda data: value(data.birdnet) if data.birdnet is not None else None,
    )


SENSORS = (
    TerraSensorDescription(
        key="health", translation_key="health", value=lambda data: data.overview.health
    ),
    _birdnet("latest_bird", lambda data: data.latest_bird),
    _birdnet(
        "latest_bird_at",
        lambda data: data.latest_bird_at,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    _birdnet(
        "latest_bird_confidence", lambda data: data.latest_confidence, unit=PERCENTAGE
    ),
    _birdnet("latest_bird_scientific_name", lambda data: data.latest_scientific_name),
    _birdnet("birdnet_detections", lambda data: data.total),
    _birdnet("birdnet_unique_species", lambda data: data.unique_species),
    _birdnet(
        "birdnet_status", lambda data: data.health, category=EntityCategory.DIAGNOSTIC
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
        enabled_default=False,
    ),
    _telemetry("storage_status", "storage", "volume.state", numeric=False),
    _telemetry(
        "storage_free",
        "storage",
        "volume.freeBytes",
        unit=UnitOfInformation.BYTES,
        suggested_unit=UnitOfInformation.GIGABYTES,
        suggested_precision=2,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=MEASUREMENT,
    ),
    _telemetry(
        "storage_used",
        "storage",
        "volume.usedBytes",
        unit=UnitOfInformation.BYTES,
        suggested_unit=UnitOfInformation.GIGABYTES,
        suggested_precision=2,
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
    _telemetry(
        "radio_24_frames",
        "radio",
        "receivers.radio24.validFrames",
        enabled_default=False,
    ),
    _telemetry("radio_434_status", "radio", "receivers.radio434.state", numeric=False),
    _telemetry(
        "radio_434_frames",
        "radio",
        "receivers.radio434.validFrames",
        enabled_default=False,
    ),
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
    portal_url = cast(TerraPortalData, entry.data)[CONF_PORTAL_URL]
    async_add_entities(
        [
            *(
                TerraSensor(entry.runtime_data, description, portal_url)
                for description in SENSORS
            ),
            TerraDetectionHistory(entry.runtime_data, portal_url),
        ]
    )


class TerraSensor(TerraEntity, SensorEntity):
    """A read-only value associated with a Terra Station device."""

    entity_description: TerraSensorDescription

    def __init__(
        self,
        coordinator: TerraCoordinator,
        description: TerraSensorDescription,
        portal_url: str,
    ) -> None:
        super().__init__(coordinator, description.key, portal_url)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Keep optional endpoint failures local to their sensors."""
        endpoint = self.entity_description.endpoint
        if endpoint == BIRDNET_ENDPOINT:
            return super().available and self.coordinator.data.birdnet is not None
        return super().available and (
            endpoint is None or endpoint in self.coordinator.data.telemetry
        )

    @property
    def native_value(self) -> SensorValue:
        """Return the latest value."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Link to a species search without making a Wikipedia request."""
        if self.entity_description.key != "latest_bird":
            return None
        birdnet = self.coordinator.data.birdnet
        if birdnet is None:
            return None
        name = (birdnet.latest_scientific_name or "").strip() or (
            birdnet.latest_bird or ""
        ).strip()
        if not name:
            return None
        query = urlencode({"search": name})
        return {
            "wikipedia_url": f"https://en.wikipedia.org/wiki/Special:Search?{query}"
        }


class TerraDetectionHistory(TerraSensor):
    """Expose the rolling portal history without recording its rows in HA."""

    _unrecorded_attributes = frozenset({"detections"})

    def __init__(self, coordinator: TerraCoordinator, portal_url: str) -> None:
        super().__init__(
            coordinator,
            _birdnet(DETECTION_HISTORY, lambda data: len(data.detections)),
            portal_url,
        )

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return display data and whether the portal history could be read in full."""
        birdnet = self.coordinator.data.birdnet
        if birdnet is None:
            return None
        return {
            "history_complete": birdnet.history_complete,
            "detections": [
                {
                    "name": row.name,
                    "scientific_name": row.scientific_name,
                    "confidence": row.confidence,
                    "detected_at": row.detected_at.isoformat(),
                    "clip_ref": row.clip_ref,
                }
                for row in birdnet.detections
            ],
        }
