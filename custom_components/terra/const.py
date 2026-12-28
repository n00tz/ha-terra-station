"""Constants for the Terra Station integration."""

DOMAIN = "terra"
CONF_PORTAL_URL = "portal_url"
CONF_DISCOVERY_MAC = "discovery_mac"
CONF_MIN_CONFIDENCE = "minimum_confidence"
DEFAULT_MIN_CONFIDENCE = 50
BIRDNET_ENDPOINT = "birdnet"
WRONG_STATION = "wrong_station"


def wrong_station_issue(entry_id: str) -> str:
    """Return the repair issue ID scoped to one config entry."""
    return f"{WRONG_STATION}_{entry_id}"
