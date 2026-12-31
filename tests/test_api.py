"""Verify the portal client against a local HTTP server."""

import asyncio

import pytest
from aiohttp import ClientSession, CookieJar, web

from custom_components.terra import api
from custom_components.terra.api import (
    TerraAuthError,
    TerraClient,
    TerraError,
    async_probe_portal,
    portal_origin,
)


@pytest.mark.asyncio
async def test_poll_reuses_cookie_and_renews_it_once(aiohttp_server):
    logins = 0
    expected_cookie = "cookie-1"

    async def login(request):
        nonlocal logins
        assert await request.json() == {"password": "test-password"}
        logins += 1
        response = web.json_response({"authenticated": True})
        response.set_cookie("session", f"cookie-{logins}", httponly=True)
        return response

    async def overview(request):
        if request.cookies.get("session") != expected_cookie:
            return web.json_response({"code": "session_expired"}, status=401)
        return web.json_response(
            {
                "station": {"id": "test-station", "name": "Terra"},
                "overall": "ok",
            }
        )

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    server = await aiohttp_server(app)
    async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as session:
        client = TerraClient(session, server.make_url("/"), "test-password")
        data = await client.async_overview()
        assert data.station_id == "test-station"
        assert await client.async_overview() == data
        assert logins == 1

        expected_cookie = "cookie-2"
        assert await client.async_overview() == data
        assert logins == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"),
    [(401, TerraAuthError), (307, TerraError), (429, TerraError)],
)
async def test_login_failures_are_not_retried(aiohttp_server, status, error):
    calls = []

    async def login(request):
        calls.append(request.path)
        return web.Response(status=status, headers={"Location": "/redirected"})

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_post("/redirected", login)
    server = await aiohttp_server(app)
    async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as session:
        client = TerraClient(session, server.make_url("/"), "test-password")
        with pytest.raises(error) as exc:
            await client.async_overview()
        assert type(exc.value) is error
    assert calls == ["/api/portal/session"]


def test_portal_origin_rejects_embedded_credentials():
    with pytest.raises(ValueError):
        portal_origin("http://user:password@terra.local")
    assert (
        str(portal_origin("http://terra.local:8080/#/home"))
        == "http://terra.local:8080"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("redirect", [True, False])
async def test_discovery_probe_rejects_redirects_and_invalid_json(
    aiohttp_server, redirect
):
    async def probe(request):
        if redirect:
            return web.Response(status=302, headers={"Location": "/not-the-portal"})
        return web.Response(
            status=401, text="{bad-json", content_type="application/json"
        )

    async def unexpected_redirect(request):
        pytest.fail("The discovery probe followed a redirect")

    app = web.Application()
    app.router.add_get("/api/portal/session", probe)
    app.router.add_get("/not-the-portal", unexpected_redirect)
    server = await aiohttp_server(app)
    async with ClientSession() as session:
        assert not await async_probe_portal(session, server.make_url("/"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "error", "message"),
    [
        (403, {}, TerraAuthError, "session was rejected"),
        (200, None, TerraError, "Could not read the Terra portal response"),
        (200, [], TerraError, "Expected a JSON object"),
        (200, {"station": {}, "overall": "ok"}, TerraError, "Invalid Terra overview"),
        (200, {"station": [], "overall": "ok"}, TerraError, "Invalid Terra overview"),
        (
            200,
            {"station": {"id": "test-station", "name": "Terra"}, "overall": None},
            TerraError,
            "Invalid Terra overview",
        ),
        (
            200,
            {"station": {"id": "", "name": "Terra"}, "overall": "ok"},
            TerraError,
            "Invalid Terra overview",
        ),
        (
            200,
            {"station": {"id": "test-station", "name": 123}, "overall": "ok"},
            TerraError,
            "Invalid Terra overview",
        ),
    ],
)
async def test_overview_rejects_bad_responses(
    aiohttp_server, status, body, error, message
):
    logins = 0

    async def login(request):
        nonlocal logins
        logins += 1
        response = web.json_response({"authenticated": True})
        response.set_cookie("session", "test-session")
        return response

    async def overview(request):
        if body is None:
            return web.Response(text="<html>Portal temporarily unavailable</html>")
        return web.json_response(body, status=status)

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    server = await aiohttp_server(app)
    async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as session:
        client = TerraClient(session, server.make_url("/"), "test-password")
        with pytest.raises(error, match=message):
            await client.async_overview()
    assert logins == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "overrides", "detection"),
    [
        (401, {}, {}),
        (200, {"health": {"state": True}}, {}),
        (200, {"summary": {"total": True, "uniqueSpecies": 1}}, {}),
        (200, {"summary": {"total": 0, "uniqueSpecies": 1}}, {}),
        (200, {"detections": [None]}, {}),
        (200, {}, {"commonName": None}),
        (200, {}, {"confidence": "0.9"}),
        (200, {}, {"confidence": 0.49}),
        (200, {}, {"detectedAt": 1767438000}),
        (200, {}, {"detectedAt": "2026-01-03T11:00:00"}),
    ],
)
async def test_birdnet_ignores_invalid_optional_data(
    aiohttp_server, status, overrides, detection
):
    async def birdnet(request):
        return web.json_response(
            {
                "health": {"state": "ok"},
                "summary": {"total": 1, "uniqueSpecies": 1},
                "detections": [
                    {
                        "commonName": "Chickadee",
                        "scientificName": "Poecile atricapillus",
                        "confidence": 0.75,
                        "detectedAt": "2026-01-03T11:00:00Z",
                        **detection,
                    }
                ],
                **overrides,
            },
            status=status,
        )

    app = web.Application()
    app.router.add_get("/api/portal/birdnet", birdnet)
    server = await aiohttp_server(app)
    async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as session:
        client = TerraClient(session, server.make_url("/"), "test-password")
        assert await client.async_birdnet(50) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "expected_ids", "complete", "queries"),
    [
        ("overlap", ("a", "b", "c"), True, [None, "next", "last"]),
        ("bad_row", ("a", "b"), False, [None, "next"]),
        ("bad_page", ("a",), False, [None, "next"]),
        ("repeated_cursor", ("a", "b"), False, [None, "next"]),
        ("failed_page", ("a",), False, [None, "next"]),
        ("missing_cursor", ("a",), False, [None]),
        ("budget", ("a",), False, [None]),
        ("timeout", ("a",), False, [None, "next"]),
    ],
)
async def test_birdnet_history_is_bounded_and_keeps_the_summary(
    aiohttp_server, monkeypatch, mode, expected_ids, complete, queries
):
    def row(id_, minute):
        return {
            "id": id_,
            "commonName": "Chickadee",
            "scientificName": "Poecile atricapillus",
            "confidence": 0.5,
            "detectedAt": f"2026-01-03T11:{minute}:00Z",
        }

    a, b, c = row("a", "30"), row("b", "20"), row("c", "10")
    seen = []
    if mode == "budget":
        monkeypatch.setattr(api, "_BIRDNET_MAX_PAGES", 1)

    async def birdnet(request):
        cursor = request.query.get("cursor")
        seen.append(cursor)
        assert request.query["minConfidence"] == "0.5"
        if cursor is None:
            return web.json_response(
                {
                    "health": {"state": "ok"},
                    "summary": {"total": 3, "uniqueSpecies": 1},
                    "detections": [a],
                    "hasMore": True,
                    "nextCursor": "" if mode == "missing_cursor" else "next",
                }
            )
        if mode == "failed_page":
            return web.Response(status=503)
        if mode == "bad_page":
            return web.json_response({"detections": None})
        if mode == "bad_row":
            return web.json_response(
                {"detections": [b, {**c, "confidence": 0.49}], "hasMore": False}
            )
        if mode == "repeated_cursor":
            return web.json_response(
                {"detections": [b], "hasMore": True, "nextCursor": "next"}
            )
        if cursor == "next":
            return web.json_response(
                {"detections": [c, a], "hasMore": True, "nextCursor": "last"}
            )
        return web.json_response({"detections": [b], "hasMore": False})

    app = web.Application()
    app.router.add_get("/api/portal/birdnet", birdnet)
    server = await aiohttp_server(app)
    async with ClientSession() as session:
        client = TerraClient(session, server.make_url("/"), "test-password")
        if mode == "timeout":
            original = client._optional_get

            async def stall_after_request(endpoint, params):
                response = await original(endpoint, params)
                if "cursor" in params:
                    await asyncio.Event().wait()
                return response

            monkeypatch.setattr(api, "_BIRDNET_HISTORY_TIMEOUT", 0.1)
            monkeypatch.setattr(client, "_optional_get", stall_after_request)
        result = await client.async_birdnet(50)
    assert result is not None
    assert result.total == 3
    assert result.latest_bird == "Chickadee"
    assert tuple(detection.id for detection in result.detections) == expected_ids
    assert result.history_complete is complete
    assert seen == queries
