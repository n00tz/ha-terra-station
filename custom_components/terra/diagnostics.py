"""Share troubleshooting information without exporting raw portal responses."""

from homeassistant.core import HomeAssistant

from .const import minimum_confidence
from .coordinator import TerraConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TerraConfigEntry
) -> dict[str, object]:
    """Return software versions and endpoint availability without private data."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "firmware": data.overview.firmware,
        "portal_version": data.overview.portal_version,
        "minimum_confidence": minimum_confidence(entry.options),
        "last_update_success": coordinator.last_update_success,
        "last_successful_poll": {
            "telemetry_endpoints": sorted(data.telemetry),
            "birdnet_available": data.birdnet is not None,
        },
    }
