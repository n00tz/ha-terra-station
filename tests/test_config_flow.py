"""Verify the station config flow, including recovery from errors."""

import logging
from dataclasses import dataclass

import pytest
import pytest_asyncio
from aiohttp import web
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType


@dataclass
class Portal:
    """State of the test station."""

    url: str = ""
    password: str = "first-password"
    station_id: str = "station-123"
    online: bool = True
    cookie: str = "session-1"

    def credentials(self):
        return {"portal_url": self.url, "password": self.password}


@pytest_asyncio.fixture
async def portal(aiohttp_server):
    station = Portal()

    async def login(request):
        if not station.online:
            return web.Response(status=503)
        if (await request.json())["password"] != station.password:
            return web.json_response({"code": "invalid_credentials"}, status=401)
        response = web.json_response({"authenticated": True})
        response.set_cookie("session", station.cookie)
        return response

    async def overview(request):
        if not station.online:
            return web.Response(status=503)
        if request.cookies.get("session") != station.cookie:
            return web.json_response({"code": "session_expired"}, status=401)
        return web.json_response(
            {"station": {"id": station.station_id, "name": "Backyard"}, "overall": "ok"}
        )

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    server = await aiohttp_server(app)
    station.url = str(server.make_url("/"))
    return station


async def start_setup(hass):
    result = await hass.config_entries.flow.async_init(
        "terra", context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result["flow_id"]


async def finish_setup(hass, portal, flow_id):
    result = await hass.config_entries.flow.async_configure(
        flow_id, portal.credentials()
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Backyard"
    entry = result["result"]
    assert entry.unique_id == portal.station_id
    assert entry.data == {**portal.credentials(), "portal_url": portal.url.rstrip("/")}
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "error"),
    [
        ("portal_url", "invalid_url"),
        ("base", "invalid_auth"),
        ("base", "cannot_connect"),
    ],
)
async def test_user_flow_recovers(hass, portal, field, error):
    flow_id = await start_setup(hass)
    credentials = portal.credentials()
    if error == "invalid_url":
        credentials["portal_url"] = "terra.local"
    elif error == "invalid_auth":
        credentials["password"] = "wrong-password"
    else:
        portal.online = False

    result = await hass.config_entries.flow.async_configure(flow_id, credentials)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}
    assert not hass.config_entries.async_entries("terra")

    portal.online = True
    await finish_setup(hass, portal, flow_id)


@pytest.mark.asyncio
async def test_duplicate_station_aborts(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    duplicate = await hass.config_entries.flow.async_configure(
        await start_setup(hass), portal.credentials()
    )
    assert duplicate["type"] is FlowResultType.ABORT
    assert duplicate["reason"] == "already_configured"
    assert hass.config_entries.async_entries("terra") == [entry]


@pytest.mark.asyncio
async def test_setup_retries_if_previously_configured_portal_is_offline(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    portal.online = False
    assert not await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    assert hass.states.get("sensor.backyard_health").state == "unavailable"

    portal.online = True
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.backyard_health").state == "ok"


@pytest.mark.asyncio
async def test_outage_and_recovery_are_logged_once(hass, portal, caplog):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    with caplog.at_level(logging.INFO, logger="custom_components.terra.coordinator"):
        portal.online = False
        for _ in range(2):
            await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.backyard_health").state == "unavailable"
        portal.online = True
        for _ in range(2):
            await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.backyard_health").state == "ok"

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "custom_components.terra.coordinator"
    ]
    assert messages == [
        "Error fetching Terra Station data: Unexpected portal response: HTTP 503",
        "Fetching Terra Station data recovered",
    ]


@pytest.mark.asyncio
async def test_poll_rejects_data_from_a_different_station(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    portal.station_id = "different-station"
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.backyard_health").state == "unavailable"
    assert entry.runtime_data.data.overview.station_id == entry.unique_id

    portal.station_id = entry.unique_id
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.backyard_health").state == "ok"


async def reauth_flow_id(hass, entry):
    await hass.async_block_till_done()
    [flow] = entry.async_get_active_flows(hass, {config_entries.SOURCE_REAUTH})
    assert flow["step_id"] == "reauth_confirm"
    return flow["flow_id"]


@pytest.mark.asyncio
async def test_reauth_recovers_after_password_change(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    portal.password = "replacement-password"
    portal.cookie = "session-2"
    await entry.runtime_data.async_refresh()
    flow_id = await reauth_flow_id(hass, entry)

    for online, error in ((False, "cannot_connect"), (True, "invalid_auth")):
        portal.online = online
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"password": "first-password"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": error}
        assert entry.data["password"] == "first-password"

    result = await hass.config_entries.flow.async_configure(
        flow_id, {"password": portal.password}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.unique_id == portal.station_id
    assert entry.data["password"] == portal.password
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.states.get("sensor.backyard_health").state == "ok"


@pytest.mark.asyncio
async def test_reauth_rejects_a_different_station(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    portal.station_id = "different-station"
    portal.password = "different-password"
    entry.async_start_reauth(hass)
    result = await hass.config_entries.flow.async_configure(
        await reauth_flow_id(hass, entry), {"password": portal.password}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert entry.unique_id == "station-123"
    assert entry.data["password"] == "first-password"

    portal.station_id = entry.unique_id
    entry.async_start_reauth(hass)
    result = await hass.config_entries.flow.async_configure(
        await reauth_flow_id(hass, entry), {"password": portal.password}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
