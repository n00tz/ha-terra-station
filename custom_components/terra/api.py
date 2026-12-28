"""Read-only client for the Terra Station local portal."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

_LOGGER = logging.getLogger(__name__)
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
    latest_bird: str | None
    latest_bird_at: datetime | None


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


class TerraClient:
    """Poll a station using a dedicated session cookie jar."""

    def __init__(self, session: ClientSession, origin: URL, password: str) -> None:
        self._session = session
        self._origin = origin
        self._password = password

    async def _request(
        self, method: str, endpoint: str, **kwargs: Any
    ) -> tuple[int, dict[str, Any]]:
        url = self._origin / "api" / "portal" / endpoint
        try:
            async with self._session.request(
                method,
                url,
                allow_redirects=False,
                timeout=ClientTimeout(total=10),
                **kwargs,
            ) as response:
                status = response.status
                if status not in (200, 401, 403):
                    raise TerraError(f"Unexpected portal response: HTTP {status}")
                if status != 200:
                    return status, {}
                data = await response.json()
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

    async def async_telemetry(self) -> dict[str, dict[str, Any]]:
        """Read optional endpoints with the session established by the overview."""

        async def fetch(
            endpoint: str, range_: str | None
        ) -> tuple[str, dict[str, Any] | None]:
            try:
                status, data = await self._request(
                    "GET", endpoint, params={"range": range_} if range_ else None
                )
                if status == 200:
                    return endpoint, data
                _LOGGER.debug("Skipping Terra %s: HTTP %s", endpoint, status)
            except TerraError as err:
                _LOGGER.debug("Skipping Terra %s: %s", endpoint, err)
            return endpoint, None

        # Only the overview renews the session, so parallel reads cannot race to log in.
        responses = await asyncio.gather(
            *(fetch(endpoint, range_) for endpoint, range_ in _TELEMETRY_RANGES.items())
        )
        return {endpoint: data for endpoint, data in responses if data is not None}


def _parse_overview(data: dict[str, Any]) -> Overview:
    try:
        station = data["station"]
        station_id, name, health = station["id"], station["name"], data["overall"]
        if not all(isinstance(value, str) and value for value in (station_id, health)):
            raise ValueError
        if not isinstance(name, str):
            raise TypeError
        firmware = station.get("firmwareVersion")
        birds = data["recentBirds"]
        if not isinstance(birds, list):
            raise TypeError
        detections = []
        for bird in birds:
            detected_at = datetime.fromisoformat(bird["occurredAt"])
            title = bird["title"]
            if detected_at.tzinfo is None or not isinstance(title, str):
                raise ValueError
            detections.append((detected_at, title))
        latest_at, latest = max(detections, default=(None, None))
    except (AttributeError, KeyError, TypeError, ValueError):
        raise TerraError("Invalid Terra overview data") from None
    return Overview(
        station_id,
        name or "Terra Station",
        firmware if isinstance(firmware, str) else None,
        health,
        latest,
        latest_at,
    )
