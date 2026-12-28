"""Verify the portal client against a local HTTP server."""

from datetime import UTC, datetime

import pytest
from aiohttp import ClientSession, CookieJar, web

from custom_components.terra.api import (
    TerraAuthError,
    TerraClient,
    TerraError,
    portal_origin,
)


@pytest.mark.asyncio
async def test_poll_reuses_cookie_and_renews_it_once(aiohttp_server):
    logins = 0
    expected_cookie = "cookie-1"
    birds = [
        {"title": "Chickadee", "occurredAt": "2026-01-03T11:00:00Z"},
        {"title": "Nuthatch", "occurredAt": "2026-01-03T11:30:00Z"},
    ]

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
                "recentBirds": birds,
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
        assert data.latest_bird == "Nuthatch"
        assert data.latest_bird_at == datetime(2026, 1, 3, 11, 30, tzinfo=UTC)
        assert await client.async_overview() == data
        assert logins == 1

        expected_cookie = "cookie-2"
        birds.clear()
        refreshed = await client.async_overview()
        assert refreshed.latest_bird is None
        assert refreshed.latest_bird_at is None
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
