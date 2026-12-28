"""Read-only client for the Terra Station local portal."""

import asyncio
from dataclasses import dataclass
from datetime import datetime

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

from .const import BIRDNET_ENDPOINT

type PortalObject = dict[str, object]

_TELEMETRY_RANGES = {
    "hardware": "hour",
    "storage": None,
    "audio": "minutes15",
    "gps": "hour",
    "radio": "hour",
    "network": None,
}


class TerraError(Exception):
    """The Terra portal could not provide station data."""


class TerraAuthError(TerraError):
    """The Terra portal rejected the credentials."""


@dataclass(frozen=True)
class Overview:
    """The subset of the overview used by the integration."""

    station_id: str
    name: str
    firmware: str | None
    health: str
    portal_version: str | None = None


@dataclass(frozen=True)
class Birdnet:
    """Filtered BirdNET detections and summary for the past 24 hours."""

    health: str
    total: int
    unique_species: int
    latest_bird: str | None = None
    latest_bird_at: datetime | None = None
    latest_confidence: float | None = None
    latest_scientific_name: str | None = None


def portal_origin(value: str) -> URL:
    """Validate a portal URL and return the origin used by its API."""
    url = URL(value.strip())
    if (
        url.scheme not in ("http", "https")
        or not url.host
        or url.user is not None
        or url.password is not None
        or url.query_string
    ):
        raise ValueError("Invalid Terra portal URL")
    return url.origin()


async def async_probe_portal(session: ClientSession, origin: URL) -> bool:
    """Identify a candidate portal without sending a password or following redirects."""
    try:
        async with session.get(
            origin / "api" / "portal" / "session",
            allow_redirects=False,
            timeout=ClientTimeout(total=5),
        ) as response:
            if response.status != 401:
                return False
            data: object = await response.json()
    except (ClientError, TimeoutError, ValueError):
        return False
    return (
        isinstance(data, dict)
        and data.get("code") == "session_expired"
        and data.get("messageKey") == "localPortal.login.sessionExpired"
    )


class TerraClient:
    """Poll a station using a dedicated session cookie jar."""

    def __init__(self, session: ClientSession, origin: URL, password: str) -> None:
        self._session = session
        self._origin = origin
        self._password = password

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, PortalObject]:
        url = self._origin / "api" / "portal" / endpoint
        try:
            async with self._session.request(
                method,
                url,
                allow_redirects=False,
                timeout=ClientTimeout(total=10),
                params=params,
                json=json,
                headers=headers,
            ) as response:
                status = response.status
                if status not in (200, 401, 403):
                    raise TerraError(f"Unexpected portal response: HTTP {status}")
                if status != 200:
                    return status, {}
                data: object = await response.json()
        except (ClientError, TimeoutError, ValueError):
            raise TerraError("Could not read the Terra portal response") from None
        if not isinstance(data, dict):
            raise TerraError("Expected a JSON object from the Terra portal")
        return status, data

    async def _login(self) -> None:
        status, data = await self._request(
            "POST",
            "session",
            json={"password": self._password},
            headers={"Origin": str(self._origin), "Referer": f"{self._origin}/"},
        )
        if status != 200 or data.get("authenticated") is not True:
            raise TerraAuthError("Terra portal login failed")

    async def async_overview(self) -> Overview:
        """Fetch current data and renew an expired session once."""
        url = self._origin / "api" / "portal" / "overview"
        if "session" not in self._session.cookie_jar.filter_cookies(url):
            await self._login()
        status, data = await self._request("GET", "overview")
        if status == 401:
            await self._login()
            status, data = await self._request("GET", "overview")
        if status != 200:
            raise TerraAuthError("Terra portal session was rejected")
        return _parse_overview(data)

    async def _optional_get(
        self, endpoint: str, params: dict[str, str] | None
    ) -> PortalObject | None:
        try:
            status, data = await self._request("GET", endpoint, params=params)
        except TerraError:
            return None
        return data if status == 200 else None

    async def async_telemetry(self) -> dict[str, PortalObject]:
        """Read optional endpoints with the session established by the overview."""
        # Only the overview renews the session, so parallel reads cannot race to log in.
        responses = await asyncio.gather(
            *(
                self._optional_get(endpoint, {"range": range_} if range_ else None)
                for endpoint, range_ in _TELEMETRY_RANGES.items()
            )
        )
        return {
            endpoint: data
            for endpoint, data in zip(_TELEMETRY_RANGES, responses, strict=True)
            if data is not None
        }

    async def async_birdnet(self, minimum_confidence: float) -> Birdnet | None:
        """Read the newest qualifying detection and the full filtered summary."""
        threshold = minimum_confidence / 100
        data = await self._optional_get(
            BIRDNET_ENDPOINT,
            {"range": "day", "limit": "1", "minConfidence": str(threshold)},
        )
        if data is not None:
            try:
                return _parse_birdnet(data, threshold)
            except (KeyError, TypeError, ValueError):
                return None
        return None


def _portal_object(value: object) -> PortalObject:
    if not isinstance(value, dict):
        raise TypeError
    return value


def _parse_overview(data: PortalObject) -> Overview:
    try:
        station = _portal_object(data["station"])
        station_id, name, health = station["id"], station["name"], data["overall"]
        if not isinstance(station_id, str) or not station_id:
            raise ValueError
        if not isinstance(health, str) or not health:
            raise ValueError
        if not isinstance(name, str):
            raise TypeError
        firmware = station.get("firmwareVersion")
        portal_version = station.get("portalVersion")
    except (AttributeError, KeyError, TypeError, ValueError):
        raise TerraError("Invalid Terra overview data") from None
    return Overview(
        station_id,
        name or "Terra Station",
        firmware if isinstance(firmware, str) else None,
        health,
        (portal_version.strip() or None) if isinstance(portal_version, str) else None,
    )


def _parse_birdnet(data: PortalObject, threshold: float) -> Birdnet:
    summary = _portal_object(data["summary"])
    health = _portal_object(data["health"])["state"]
    detections = data["detections"]
    total, unique_species = summary["total"], summary["uniqueSpecies"]
    if not isinstance(health, str) or not isinstance(detections, list):
        raise TypeError
    if type(total) is not int or type(unique_species) is not int:
        raise TypeError
    if not 0 <= unique_species <= total or bool(total) != bool(detections):
        raise ValueError
    if not detections:
        return Birdnet(health, total, unique_species)
    latest = _portal_object(detections[0])
    name, scientific_name = latest["commonName"], latest["scientificName"]
    confidence = latest["confidence"]
    timestamp = latest["detectedAt"]
    if (
        not isinstance(name, str)
        or not isinstance(scientific_name, str)
        or not isinstance(timestamp, str)
    ):
        raise TypeError
    if type(confidence) is not int and type(confidence) is not float:
        raise TypeError
    detected_at = datetime.fromisoformat(timestamp)
    if not threshold <= confidence <= 1 or detected_at.tzinfo is None:
        raise ValueError
    return Birdnet(
        health,
        total,
        unique_species,
        name,
        detected_at,
        round(confidence * 100, 2),
        scientific_name,
    )
