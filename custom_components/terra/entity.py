"""Common device information for Terra Station entities."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TerraCoordinator


class TerraEntity(CoordinatorEntity[TerraCoordinator]):
    """Associate an entity with its Terra Station."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: TerraCoordinator, key: str, portal_url: str
    ) -> None:
        super().__init__(coordinator)
        station = coordinator.data.overview
        software_version = station.firmware
        if station.portal_version:
            portal = f"Portal {station.portal_version}"
            software_version = (
                f"{software_version} ({portal})" if software_version else portal
            )
        self._attr_unique_id = f"{station.station_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, station.station_id)},
            name=station.name,
            manufacturer="Terra",
            model="Terra Station",
            sw_version=software_version,
            configuration_url=portal_url,
        )
