"""Verify the station config flow, including recovery from errors."""

import asyncio
import logging
from dataclasses import dataclass, field
from ipaddress import ip_address

import pytest
import pytest_asyncio
from aiohttp import web
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import translation
from homeassistant.helpers.icon import async_get_icons
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from yarl import URL

from custom_components.terra import config_flow
from custom_components.terra.const import wrong_station_issue


@dataclass
class Portal:
    """State of the test station."""

    url: str = ""
    password: str = "first-password"
    station_id: str = "station-123"
    online: bool = True
    cookie: str = "session-1"
    seen_cookies: list[str | None] = field(default_factory=list)
    versions: dict[str, object] = field(default_factory=dict)
    detections: list[dict[str, object]] = field(default_factory=list)
    birdnet_online: bool = True

    def credentials(self):
        return {"portal_url": self.url, "password": self.password}


@pytest_asyncio.fixture
async def portal(aiohttp_server):
    return await make_portal(aiohttp_server)


async def make_portal(aiohttp_server, host="127.0.0.1"):
    station = Portal()

    async def probe(request):
        assert not request.cookies and "Authorization" not in request.headers
        if not station.online:
            return web.Response(status=503)
        return web.json_response(
            {
                "code": "session_expired",
                "messageKey": "localPortal.login.sessionExpired",
            },
            status=401,
        )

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
        cookie = request.cookies.get("session")
        station.seen_cookies.append(cookie)
        if cookie != station.cookie:
            return web.json_response({"code": "session_expired"}, status=401)
        return web.json_response(
            {
                "station": {
                    "id": station.station_id,
                    "name": "Backyard",
                    **station.versions,
                },
                "overall": "ok",
            }
        )

    async def birdnet(request):
        if not station.birdnet_online:
            return web.Response(status=503)
        threshold = float(request.query["minConfidence"])
        detections = [
            detection
            for detection in station.detections
            if float(detection["confidence"]) >= threshold
        ]
        return web.json_response(
            {
                "health": {"state": "ok"},
                "summary": {
                    "total": len(detections),
                    "uniqueSpecies": len(
                        {detection["scientificName"] for detection in detections}
                    ),
                },
                "detections": detections[:1],
            }
        )

    app = web.Application()
    app.router.add_get("/api/portal/session", probe)
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    app.router.add_get("/api/portal/birdnet", birdnet)
    server = await aiohttp_server(app, host=host)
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
@pytest.mark.parametrize(
    ("versions", "software_version"),
    [
        ({"firmwareVersion": "4.36", "portalVersion": "3.0.0"}, "4.36 (Portal 3.0.0)"),
        ({"firmwareVersion": "4.36", "portalVersion": 300}, "4.36"),
        ({"firmwareVersion": "4.36", "portalVersion": " "}, "4.36"),
        ({"portalVersion": "3.0.0"}, "Portal 3.0.0"),
    ],
)
async def test_device_software_version(hass, portal, versions, software_version):
    portal.versions = versions
    await finish_setup(hass, portal, await start_setup(hass))

    device = dr.async_get(hass).async_get_device(
        identifiers={("terra", portal.station_id)}
    )
    assert device is not None
    assert device.sw_version == software_version


@pytest.mark.asyncio
async def test_stations_on_same_host_keep_session_cookies_isolated(
    hass, portal, aiohttp_server
):
    other_portal = await make_portal(aiohttp_server)
    other_portal.station_id = "station-456"
    other_portal.cookie = "independent-session"
    assert URL(portal.url).host == URL(other_portal.url).host
    first = await finish_setup(hass, portal, await start_setup(hass))
    second = await finish_setup(hass, other_portal, await start_setup(hass))

    portal.seen_cookies.clear()
    other_portal.seen_cookies.clear()
    await asyncio.gather(
        first.runtime_data.async_refresh(), second.runtime_data.async_refresh()
    )
    assert portal.seen_cookies == [portal.cookie]
    assert other_portal.seen_cookies == [other_portal.cookie]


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
        "Error fetching Terra Station data: Could not read the Terra Station local portal: Unexpected portal response: HTTP 503",
        "Fetching Terra Station data recovered",
    ]


@pytest.mark.asyncio
async def test_poll_rejects_data_from_a_different_station(hass, portal):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    issue_id = wrong_station_issue(entry.entry_id)
    registry = ir.async_get(hass)
    assert registry.async_get_issue("terra", issue_id) is None
    portal.station_id = "different-station"
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.backyard_health").state == "unavailable"
    assert entry.runtime_data.data.overview.station_id == entry.unique_id
    issue = registry.async_get_issue("terra", issue_id)
    assert issue.translation_key == "wrong_station"
    assert issue.severity is ir.IssueSeverity.ERROR

    portal.station_id = entry.unique_id
    await entry.runtime_data.async_refresh()
    assert hass.states.get("sensor.backyard_health").state == "ok"
    assert registry.async_get_issue("terra", issue_id) is None

    portal.station_id = "different-station"
    await entry.runtime_data.async_refresh()
    assert registry.async_get_issue("terra", issue_id) is not None
    devices = dr.async_get(hass)
    device = devices.async_get_device(identifiers={("terra", entry.unique_id)})
    assert device.manufacturer == "Terra"
    await hass.config_entries.async_remove(entry.entry_id)
    assert registry.async_get_issue("terra", issue_id) is None
    assert devices.async_get(device.id) is None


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


async def start_reconfigure(hass, entry):
    result = await hass.config_entries.flow.async_init(
        "terra",
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    return result["flow_id"]


@pytest.mark.asyncio
async def test_reconfigure_changes_address_and_keeps_station_and_options(
    hass, portal, aiohttp_server
):
    entry = await finish_setup(hass, portal, await start_setup(hass))
    hass.config_entries.async_update_entry(entry, options={"minimum_confidence": 70})
    new_portal = await make_portal(aiohttp_server)
    new_portal.station_id = "different-station"
    new_portal.password = "replacement-password"
    previous_data = dict(entry.data)

    result = await hass.config_entries.flow.async_configure(
        await start_reconfigure(hass, entry), new_portal.credentials()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data == previous_data

    flow_id = await start_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {**new_portal.credentials(), "password": "wrong-password"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    new_portal.station_id = entry.unique_id
    result = await hass.config_entries.flow.async_configure(
        flow_id, new_portal.credentials()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.data == {
        **new_portal.credentials(),
        "portal_url": new_portal.url.rstrip("/"),
    }
    assert entry.unique_id == new_portal.station_id
    assert entry.options == {"minimum_confidence": 70}


def discovery_info(portal, *, mac="02:00:00:00:00:01", name="terra", hostname=None):
    origin = URL(portal.url)
    return ZeroconfServiceInfo(
        ip_address=ip_address(origin.host),
        ip_addresses=[ip_address(origin.host)],
        hostname=hostname or f"{name}.local.",
        port=9,
        type="_workstation._tcp.local.",
        name=f"{name} [{mac}]._workstation._tcp.local.",
        properties={},
    )


async def start_discovery(hass, monkeypatch, portal, **kwargs):
    monkeypatch.setattr(config_flow, "PORTAL_HTTP_PORT", URL(portal.url).port)
    return await hass.config_entries.flow.async_init(
        "terra",
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=discovery_info(portal, **kwargs),
    )


@pytest.mark.asyncio
async def test_discovery_confirms_station_and_updates_its_address(
    hass, portal, monkeypatch, aiohttp_server
):
    discovered = await start_discovery(hass, monkeypatch, portal)
    assert discovered["type"] is FlowResultType.FORM
    assert discovered["step_id"] == "discovery_confirm"
    duplicate = await start_discovery(hass, monkeypatch, portal)
    assert duplicate["reason"] == "already_in_progress"

    for online, error in ((False, "cannot_connect"), (True, "invalid_auth")):
        portal.online = online
        result = await hass.config_entries.flow.async_configure(
            discovered["flow_id"], {"password": "wrong-password"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": error}
        assert not hass.config_entries.async_entries("terra")
    result = await hass.config_entries.flow.async_configure(
        discovered["flow_id"], {"password": portal.password}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.unique_id == portal.station_id
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert (await start_discovery(hass, monkeypatch, portal))[
        "reason"
    ] == "already_configured"

    moved = await make_portal(aiohttp_server, host="127.0.0.2")
    unrelated = await start_discovery(hass, monkeypatch, moved, mac="02:00:00:00:00:02")
    assert unrelated["step_id"] == "discovery_confirm"
    assert entry.data["portal_url"] == portal.url.rstrip("/")
    duplicate_station = await hass.config_entries.flow.async_configure(
        unrelated["flow_id"], {"password": moved.password}
    )
    assert duplicate_station["reason"] == "already_configured"
    assert entry.data["portal_url"] == portal.url.rstrip("/")

    updated = await start_discovery(hass, monkeypatch, moved)
    assert updated["type"] is FlowResultType.ABORT
    assert updated["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert entry.unique_id == moved.station_id
    assert entry.data["portal_url"] == moved.url.rstrip("/")
    assert entry.state is config_entries.ConfigEntryState.LOADED

    manual = await hass.config_entries.flow.async_configure(
        await start_reconfigure(hass, entry), portal.credentials()
    )
    assert manual["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    rediscovered = await start_discovery(hass, monkeypatch, moved)
    assert rediscovered["step_id"] == "discovery_confirm"
    assert entry.data["portal_url"] == portal.url.rstrip("/")
    hass.config_entries.flow.async_abort(rediscovered["flow_id"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "hostname", "online"),
    [
        ("not-terra", None, True),
        ("terra", "wrong.local.", True),
        ("terra", None, False),
    ],
)
async def test_discovery_ignores_non_portals(
    hass, portal, monkeypatch, name, hostname, online
):
    portal.online = online
    result = await start_discovery(
        hass, monkeypatch, portal, name=name, hostname=hostname
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_terra_station"


@pytest.mark.asyncio
async def test_gold_resources_load_in_home_assistant(hass):
    icons = await async_get_icons(hass, "entity", ["terra"])
    assert icons["terra"]["sensor"]["latest_bird"]["default"] == "mdi:bird"
    assert icons["terra"]["sensor"]["gps_status"]["default"] == "mdi:crosshairs-gps"
    issues = await translation.async_get_translations(hass, "en", "issues", ["terra"])
    assert "Reconfigure" in issues["component.terra.issues.wrong_station.description"]
    exceptions = await translation.async_get_translations(
        hass, "en", "exceptions", ["terra"]
    )
    assert exceptions["component.terra.exceptions.invalid_auth.message"] == (
        "The Terra Station local portal rejected the password."
    )
