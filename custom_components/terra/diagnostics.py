"""Share troubleshooting information without exporting raw portal responses."""

from homeassistant.core import HomeAssistant

from .const import CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE
from .coordinator import TerraConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TerraConfigEntry
) -> dict[str, object]:
    """Return firmware and endpoint availability without private station data."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "firmware": data.overview.firmware,
        "minimum_confidence": entry.options.get(
            CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE
        ),
        "last_update_success": coordinator.last_update_success,
        "last_successful_poll": {
            "telemetry_endpoints": sorted(data.telemetry),
            "birdnet_available": data.birdnet is not None,
        },
    }
