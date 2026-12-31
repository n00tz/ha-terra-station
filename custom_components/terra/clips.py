"""Serve station-owned BirdNET clips to authorized Home Assistant users."""

import re
from typing import cast

from aiohttp import ClientError, web
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.http.auth import async_user_not_allowed_do_auth
from homeassistant.components.http.const import KEY_HASS_USER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.http import HomeAssistantView

from .const import DETECTION_HISTORY, DOMAIN
from .coordinator import TerraConfigEntry

_BYTE_RANGE = re.compile(r"bytes=(?:[0-9]{1,18}-[0-9]{0,18}|-[0-9]{1,18})")
_NO_CACHE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


class TerraClipView(HomeAssistantView):
    """Stream one FLAC clip from the station, including single byte ranges."""

    name = "api:terra:clip"
    url = "/api/terra/clip/{entity_id}/{clip_ref}"

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(
        self, request: web.Request, entity_id: str, clip_ref: str
    ) -> web.StreamResponse:
        """Look up the reference only in the requested sensor's current history."""
        user = request[KEY_HASS_USER]
        if async_user_not_allowed_do_auth(
            self.hass, user, request
        ) or not user.permissions.check_entity(entity_id, POLICY_READ):
            raise web.HTTPForbidden
        entity = er.async_get(self.hass).async_get(entity_id)
        if entity is None or entity.disabled or entity.config_entry_id is None:
            raise web.HTTPNotFound
        entry = self.hass.config_entries.async_get_entry(entity.config_entry_id)
        if (
            entry is None
            or entry.domain != DOMAIN
            or entity.unique_id != f"{entry.unique_id}_{DETECTION_HISTORY}"
            or entry.state is not ConfigEntryState.LOADED
        ):
            raise web.HTTPNotFound
        coordinator = cast(TerraConfigEntry, entry).runtime_data
        birdnet = coordinator.data.birdnet
        if not coordinator.last_update_success or birdnet is None:
            raise web.HTTPServiceUnavailable
        filename = next(
            (row.clip_name for row in birdnet.detections if row.clip_ref == clip_ref),
            None,
        )
        if filename is None:
            raise web.HTTPNotFound(headers=_NO_CACHE)

        byte_range = request.headers.get("Range")
        if byte_range is not None and not _BYTE_RANGE.fullmatch(byte_range):
            raise web.HTTPBadRequest
        response = None
        try:
            async with coordinator.client.async_open_clip(
                filename, byte_range
            ) as upstream:
                headers = dict(_NO_CACHE)
                for key in ("Accept-Ranges", "Content-Range"):
                    if key in upstream.headers:
                        headers[key] = upstream.headers[key]
                if upstream.status in (404, 410):
                    raise web.HTTPNotFound(headers=_NO_CACHE)
                if upstream.status == 416:
                    raise web.HTTPRequestRangeNotSatisfiable(headers=headers)
                if upstream.status not in (200, 206) or upstream.content_type not in (
                    "audio/flac",
                    "audio/x-flac",
                ):
                    raise web.HTTPBadGateway
                if upstream.content_length is not None:
                    headers["Content-Length"] = str(upstream.content_length)
                response = web.StreamResponse(status=upstream.status, headers=headers)
                response.content_type = "audio/flac"
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(64 * 1024):
                    await response.write(chunk)
        except (ClientError, TimeoutError, ConnectionError):
            if response is None or not response.prepared:
                raise web.HTTPBadGateway from None
            response.force_close()
            if transport := request.transport:
                transport.close()
        return response
