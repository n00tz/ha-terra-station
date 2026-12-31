"""Constants for the Terra Station integration."""

from collections.abc import Mapping
from typing import Final, NotRequired, ReadOnly, TypedDict, cast

DOMAIN = "terra"
CONF_PORTAL_URL: Final = "portal_url"
CONF_DISCOVERY_MAC: Final = "discovery_mac"
CONF_MIN_CONFIDENCE = "minimum_confidence"
CONF_INKY_URL = "inky_url"
DEFAULT_MIN_CONFIDENCE = 50
BIRDNET_ENDPOINT = "birdnet"
DETECTION_HISTORY = "birdnet_detection_history"
WRONG_STATION = "wrong_station"


class TerraPortalData(TypedDict):
    """Fields saved by the validated Terra config flow."""

    portal_url: ReadOnly[str]
    password: ReadOnly[str]
    discovery_mac: NotRequired[ReadOnly[str]]


def minimum_confidence(options: Mapping[str, object]) -> float:
    """Return the confidence validated by the options flow, or its default."""
    return cast(float, options.get(CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE))


def inky_url(options: Mapping[str, object]) -> str:
    """Return the validated controller URL, or an empty string when disabled."""
    return cast(str, options.get(CONF_INKY_URL, ""))


def wrong_station_issue(entry_id: str) -> str:
    """Return the repair issue ID scoped to one config entry."""
    return f"{WRONG_STATION}_{entry_id}"
