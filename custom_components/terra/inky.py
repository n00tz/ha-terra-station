"""Read approved portraits from a user-configured Inky Bird controller."""

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

_LOGGER = logging.getLogger(__name__)
_PORTRAIT_PATH = re.compile(r"species/[0-9]+-[a-z0-9-]+/portrait\.png")
_SHA256 = re.compile(r"[a-f0-9]{64}")
_CATALOG_LIMIT = 4 * 1024 * 1024
_PORTRAIT_LIMIT = 12 * 1024 * 1024
_CATALOG_TTL = 300
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class Portrait:
    """An approved asset pinned to a catalog revision."""

    path: str
    sha256: str


def controller_origin(value: str) -> URL:
    """Accept an HTTP(S) controller origin, not a credential or proxy path."""
    url = URL(value.strip())
    if (
        url.scheme not in ("http", "https")
        or not url.host
        or url.user is not None
        or url.password is not None
        or url.path != "/"
        or url.query_string
        or url.fragment
    ):
        raise ValueError("Invalid Inky Bird controller URL")
    return url.origin()


class InkyBirdClient:
    """Use Inky's read-only catalog and active portrait routes."""

    def __init__(self, session: ClientSession, origin: URL) -> None:
        self._session = session
        self._origin = origin
        self._catalog: dict[str, Portrait] | None = None
        self._refresh_at = 0.0
        self._catalog_available: bool | None = None

    async def _read(self, url: URL, content_type: str, limit: int) -> bytes | None:
        try:
            async with self._session.get(
                url, allow_redirects=False, timeout=ClientTimeout(total=4)
            ) as response:
                if response.status != 200 or response.content_type != content_type:
                    return None
                try:
                    await response.content.readexactly(limit + 1)
                except asyncio.IncompleteReadError as err:
                    return err.partial
        except (ClientError, TimeoutError):
            return None
        return None

    async def async_read_catalog(self) -> dict[str, Portrait] | None:
        """Return approved portraits indexed by scientific name."""
        body = await self._read(
            self._origin / "v1" / "catalog", "application/json", _CATALOG_LIMIT
        )
        if body is None:
            return None
        try:
            data: object = json.loads(body)
        except (ValueError, RecursionError):
            return None
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            return None
        species: object = data.get("species")
        if not isinstance(species, list):
            return None
        portraits: dict[str, Portrait] = {}
        for entry in species:
            if not isinstance(entry, dict):
                continue
            name, path = entry.get("scientific_name"), entry.get("portrait_path")
            checksum = entry.get("portrait_sha256")
            if (
                isinstance(name, str)
                and name.strip()
                and isinstance(path, str)
                and _PORTRAIT_PATH.fullmatch(path)
                and isinstance(checksum, str)
                and _SHA256.fullmatch(checksum)
            ):
                portraits[name.strip().casefold()] = Portrait(path, checksum)
        return portraits

    async def async_find_portrait(self, scientific_name: str) -> Portrait | None:
        """Find the current species using a short-lived catalog cache."""
        if monotonic() >= self._refresh_at:
            self._catalog = await self.async_read_catalog()
            available = self._catalog is not None
            if (
                self._catalog_available is not None
                and available != self._catalog_available
            ):
                _LOGGER.info(
                    "Inky Bird catalog %s", "recovered" if available else "unavailable"
                )
            self._catalog_available = available
            self._refresh_at = monotonic() + _CATALOG_TTL
        return (self._catalog or {}).get(scientific_name.strip().casefold())

    async def async_read_portrait(self, portrait: Portrait) -> bytes | None:
        """Get a PNG from the configured controller without following redirects."""
        url = (self._origin / "v1" / "assets" / portrait.path).with_query(
            sha256=portrait.sha256
        )
        body = await self._read(url, "image/png", _PORTRAIT_LIMIT)
        if (
            body
            and body.startswith(_PNG_SIGNATURE)
            and sha256(body).hexdigest() == portrait.sha256
        ):
            return body
        return None
