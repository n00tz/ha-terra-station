"""Verify on-demand clip streaming through Home Assistant's HTTP server."""

from datetime import timedelta

import pytest
import pytest_asyncio
from aiohttp import ClientPayloadError, web
from homeassistant import config_entries
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.http.auth import async_sign_path
from homeassistant.helpers import entity_registry as er

HISTORY = "sensor.backyard_birdnet_detection_history"
CLIP = b"fLaC" + b"station clip" * 9000


@pytest_asyncio.fixture
async def playback(hass, aiohttp_server, aiohttp_client):
    """Start a test station and configure it using the real integration."""
    row = {
        "commonName": "Chickadee",
        "scientificName": "Poecile atricapillus",
        "confidence": 0.8,
        "detectedAt": "2026-01-03T11:00:00Z",
    }
    rows = [
        dict(row, id="first", clipAvailable=True, clipId="clips/chickadee.flac"),
        dict(row, id="second", clipAvailable=True, clipId="chickadee.flac"),
        dict(row, id="third", clipAvailable=True, clipId="clips/../private.flac"),
        dict(row, id="fourth", clipAvailable=False, clipId="chickadee.flac"),
    ]
    upstream = {"requests": [], "mode": "audio"}

    async def login(request):
        response = web.json_response({"authenticated": True})
        response.set_cookie("session", "station-only")
        return response

    async def overview(request):
        assert request.cookies["session"] == "station-only"
        return web.json_response(
            {"station": {"id": "bird-station", "name": "Backyard"}, "overall": "ok"}
        )

    async def birdnet(request):
        if upstream["mode"] == "offline":
            return web.Response(status=503)
        return web.json_response(
            {
                "health": {"state": "ok"},
                "summary": {
                    "total": len(rows),
                    "uniqueSpecies": int(bool(rows)),
                },
                "detections": rows,
            }
        )

    async def clip(request):
        assert request.cookies["session"] == "station-only"
        byte_range = request.headers.get("Range")
        upstream["requests"].append((request.match_info["filename"], byte_range))
        mode = upstream["mode"]
        if mode == "gone":
            return web.Response(status=404)
        if mode == "redirect":
            raise web.HTTPFound("/api/portal/overview")
        if mode == "html":
            return web.Response(content_type="text/html", text="not audio")
        if mode == "denied":
            return web.Response(status=401)
        if mode == "disconnect":
            request.transport.abort()
            return web.Response()
        headers = {"Accept-Ranges": "bytes", "Set-Cookie": "private=station-only"}
        if mode == "truncated":
            response = web.StreamResponse(
                headers={"Content-Length": "64", "Content-Type": "audio/flac"}
            )
            await response.prepare(request)
            await response.write(b"fLaC")
            request.transport.close()
            return response
        if byte_range == "bytes=1-3":
            headers["Content-Range"] = f"bytes 1-3/{len(CLIP)}"
            return web.Response(
                status=206, content_type="audio/flac", body=CLIP[1:4], headers=headers
            )
        if byte_range:
            headers["Content-Range"] = f"bytes */{len(CLIP)}"
            return web.Response(status=416, headers=headers)
        return web.Response(content_type="audio/flac", body=CLIP, headers=headers)

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    app.router.add_get("/api/portal/birdnet", birdnet)
    app.router.add_get("/api/portal/storage/file/clips/{filename}", clip)
    station = await aiohttp_server(app)
    result = await hass.config_entries.flow.async_init(
        "terra",
        context={"source": config_entries.SOURCE_USER},
        data={"portal_url": str(station.make_url("/")), "password": "station-password"},
    )
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    client = await aiohttp_client(hass.http.app)
    admin = await hass.auth.async_create_user("Admin", group_ids=[GROUP_ID_ADMIN])
    token = await hass.auth.async_create_refresh_token(admin, "http://localhost")
    state = hass.states.get(HISTORY)
    clip_refs = [row["clip_ref"] for row in state.attributes["detections"]]
    assert clip_refs[0] != clip_refs[1]
    assert clip_refs[2:] == [None, None]
    return client, entry, token, upstream, clip_refs[0], rows


def signed(hass, token, path):
    return async_sign_path(hass, path, timedelta(minutes=5), refresh_token_id=token.id)


@pytest.mark.asyncio
async def test_streams_only_on_demand_with_ha_authentication(hass, playback):
    client, entry, token, upstream, ref, rows = playback
    path = f"/api/terra/clip/{HISTORY}/{ref}"
    url = signed(hass, token, path)
    resource = await client.get("/terra/terra-detections-card.js")
    assert resource.status == 200
    assert 'customElements.define("terra-detections-card"' in await resource.text()
    assert (await client.get(path)).status == 401
    assert (await client.get(url.replace(ref, "changed"))).status == 401
    assert upstream["requests"] == []

    async with client.get(url) as response:
        assert response.status == 200
        assert response.content_type == "audio/flac"
        assert "no-store" in response.headers["Cache-Control"]
        assert "Set-Cookie" not in response.headers
        assert await response.read() == CLIP
    async with client.get(url, headers={"Range": "bytes=1-3"}) as response:
        assert response.status == 206
        assert response.headers["Content-Range"] == f"bytes 1-3/{len(CLIP)}"
        assert await response.read() == CLIP[1:4]
    async with client.get(url, headers={"Range": "bytes=9999999-"}) as response:
        assert response.status == 416
        assert response.headers["Content-Range"] == f"bytes */{len(CLIP)}"
    assert upstream["requests"] == [
        ("chickadee.flac", None),
        ("chickadee.flac", "bytes=1-3"),
        ("chickadee.flac", "bytes=9999999-"),
    ]
    rows.pop(0)
    await entry.runtime_data.async_refresh()
    assert (await client.get(url)).status == 404
    assert len(upstream["requests"]) == 3


@pytest.mark.asyncio
async def test_rejects_unreadable_entities_invalid_ranges_and_unavailable_history(
    hass, playback
):
    client, entry, token, upstream, ref, _ = playback
    path = f"/api/terra/clip/{HISTORY}/{ref}"
    url = signed(hass, token, path)
    restricted = await hass.auth.async_create_user("Restricted")
    restricted_token = await hass.auth.async_create_refresh_token(
        restricted, "http://localhost"
    )
    assert (await client.get(signed(hass, restricted_token, path))).status == 403
    for entity_id in ("sensor.missing", "sensor.backyard_latest_bird"):
        wrong = signed(hass, token, f"/api/terra/clip/{entity_id}/{ref}")
        assert (await client.get(wrong)).status == 404
    assert (await client.get(url, headers={"Range": "bytes=0-4,7-9"})).status == 400
    registry = er.async_get(hass)
    registry.async_update_entity(HISTORY, disabled_by=er.RegistryEntryDisabler.USER)
    assert (await client.get(url)).status == 404
    registry.async_update_entity(HISTORY, disabled_by=None)
    upstream["mode"] = "offline"
    await entry.runtime_data.async_refresh()
    assert (await client.get(url)).status == 503
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await client.get(url)).status == 404
    assert not upstream["requests"]


@pytest.mark.asyncio
async def test_portal_clip_errors_do_not_leak_upstream_content(hass, playback):
    client, _, token, upstream, ref, _ = playback
    url = signed(hass, token, f"/api/terra/clip/{HISTORY}/{ref}")
    for mode, status in [
        ("gone", 404),
        ("denied", 502),
        ("redirect", 502),
        ("html", 502),
        ("disconnect", 502),
    ]:
        upstream["mode"] = mode
        async with client.get(url) as response:
            assert response.status == status
            assert response.content_type != "audio/flac"
    upstream["mode"] = "truncated"
    async with client.get(url) as response:
        assert response.status == 200
        with pytest.raises(ClientPayloadError):
            await response.read()
