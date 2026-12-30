"""Exercise Inky Bird's read-only catalog and image contract."""

import asyncio
import logging
from dataclasses import dataclass, field
from hashlib import sha256

import pytest
import pytest_asyncio
from aiohttp import ClientConnectionError, ClientSession, web
from homeassistant.auth import auth_manager_from_config
from homeassistant.components.image import async_get_image
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from test_config_flow import finish_setup, make_portal, start_setup
from yarl import URL

from custom_components.terra import inky

PNG = b"\x89PNG\r\n\x1a\nsynthetic portrait"
PORTRAIT = inky.Portrait(
    "species/145310-black-capped-chickadee/portrait.png", sha256(PNG).hexdigest()
)


@dataclass
class Controller:
    """Mutable test controller serving an Inky-style versioned catalog."""

    url: str = ""
    requests: list[str] = field(default_factory=list)
    catalog: web.Response | None = None
    asset: web.Response | None = None


@pytest_asyncio.fixture
async def controller(aiohttp_server):
    server = Controller()

    async def catalog(request):
        assert "Authorization" not in request.headers and not request.cookies
        server.requests.append(request.path)
        if server.catalog is not None:
            return server.catalog
        response = web.json_response(
            {
                "schema_version": 1,
                "species": [
                    None,
                    {
                        "scientific_name": "Pica pica",
                        "portrait_path": "//example.com/a.png",
                    },
                    {
                        "scientific_name": "Poecile atricapillus",
                        "portrait_path": PORTRAIT.path,
                        "portrait_sha256": PORTRAIT.sha256,
                    },
                ],
            }
        )
        response.set_cookie("session", "inky-test-cookie")
        return response

    async def asset(request):
        assert "Authorization" not in request.headers and not request.cookies
        assert request.query["sha256"] == PORTRAIT.sha256
        server.requests.append(request.path)
        if server.asset is not None:
            return server.asset
        return web.Response(body=PNG, content_type="image/png")

    app = web.Application()
    app.router.add_get("/v1/catalog", catalog)
    app.router.add_get(f"/v1/assets/{PORTRAIT.path}", asset)

    async def unexpected(request):
        pytest.fail("Followed redirect")

    app.router.add_get("/unexpected", unexpected)
    server.url = str((await aiohttp_server(app)).make_url("/"))
    return server


@pytest.mark.parametrize(
    "url",
    [
        "ftp://inky.local",
        "http://",
        "http://user@inky.local",
        "http://user:secret@inky.local",
        "http://inky.local/app",
        "http://inky.local/?key=value",
        "http://inky.local/#art",
    ],
)
def test_reject_unsupported_controller_url(url):
    with pytest.raises(ValueError):
        inky.controller_origin(url)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        pytest.param(
            lambda: web.Response(status=302, headers={"Location": "/unexpected"}),
            id="redirect",
        ),
        pytest.param(lambda: web.Response(text="not JSON"), id="wrong-content-type"),
        pytest.param(
            lambda: web.Response(body=b"\xff", content_type="application/json"),
            id="malformed-json",
        ),
        pytest.param(lambda: web.json_response([]), id="not-an-object"),
        pytest.param(
            lambda: web.json_response({"schema_version": 2}), id="wrong-version"
        ),
        pytest.param(
            lambda: web.json_response({"schema_version": 1, "species": {}}),
            id="invalid-species",
        ),
    ],
)
async def test_invalid_catalog(controller, response):
    controller.catalog = response()
    async with ClientSession() as session:
        client = inky.InkyBirdClient(session, inky.controller_origin(controller.url))
        assert await client.async_read_catalog() is None
    assert controller.requests == ["/v1/catalog"]


@pytest.mark.asyncio
async def test_catalog_cache_and_failure_recovery(controller, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=inky.__name__)
    now = 0
    monkeypatch.setattr(inky, "monotonic", lambda: now)
    async with ClientSession() as session:
        client = inky.InkyBirdClient(session, inky.controller_origin(controller.url))
        assert await client.async_find_portrait("  POECILE atricapillus  ") == PORTRAIT
        assert await client.async_find_portrait("Pica pica") is None
        assert controller.requests == ["/v1/catalog"]

        now += 301
        controller.catalog = web.Response(status=503)
        assert await client.async_find_portrait("Poecile atricapillus") is None
        assert await client.async_find_portrait("Poecile atricapillus") is None
        assert controller.requests == ["/v1/catalog"] * 2

        now += 301
        controller.catalog = None
        assert await client.async_find_portrait("Poecile atricapillus") == PORTRAIT
    assert controller.requests == ["/v1/catalog"] * 3
    assert [
        record.message for record in caplog.records if record.name == inky.__name__
    ] == [
        "Inky Bird catalog unavailable",
        "Inky Bird catalog recovered",
    ]


@pytest.mark.asyncio
async def test_connection_failure_is_optional(controller, monkeypatch):
    def fail(*args, **kwargs):
        raise ClientConnectionError

    async with ClientSession() as session:
        client = inky.InkyBirdClient(session, inky.controller_origin(controller.url))
        monkeypatch.setattr(session, "get", fail)
        assert await client.async_find_portrait("Poecile atricapillus") is None


@pytest.mark.asyncio
async def test_portrait_requires_correct_format_checksum_and_size(
    controller, monkeypatch
):
    async with ClientSession() as session:
        client = inky.InkyBirdClient(session, inky.controller_origin(controller.url))
        assert await client.async_read_portrait(PORTRAIT) == PNG

        controller.asset = web.Response(body=b"not a PNG", content_type="image/png")
        assert await client.async_read_portrait(PORTRAIT) is None
        controller.asset = web.Response(
            body=PNG + b"tampered", content_type="image/png"
        )
        assert await client.async_read_portrait(PORTRAIT) is None
        controller.asset = None
        monkeypatch.setattr(inky, "_PORTRAIT_LIMIT", len(PNG) - 1)
        assert await client.async_read_portrait(PORTRAIT) is None


@pytest.mark.asyncio
async def test_optional_artwork_and_wikipedia(
    hass, aiohttp_server, aiohttp_client, controller, monkeypatch
):
    hass.auth = await auth_manager_from_config(hass, [], [])
    now = 0
    monkeypatch.setattr(inky, "monotonic", lambda: now)
    portal = await make_portal(aiohttp_server)
    portal.detections = [
        {
            "commonName": "Black-capped Chickadee",
            "scientificName": "Poecile atricapillus",
            "confidence": 0.8,
            "detectedAt": "2026-01-03T11:00:00Z",
        }
    ]
    entry = await finish_setup(hass, portal, await start_setup(hass))
    image_id = "image.backyard_latest_bird_illustration"
    bird_id = "sensor.backyard_latest_bird"
    assert hass.states.get(image_id) is None
    assert not controller.requests
    assert URL(hass.states.get(bird_id).attributes["wikipedia_url"]).query[
        "search"
    ] == ("Poecile atricapillus")

    async def save(url, minimum=50, flow=None):
        if flow is None:
            flow = await hass.config_entries.options.async_init(entry.entry_id)
        data = {"minimum_confidence": minimum}
        if url is not None:
            data["inky_url"] = url
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], data
        )
        await hass.async_block_till_done()
        return result

    form = await save("not a controller")
    assert form["errors"] == {"inky_url": "invalid_inky_url"}
    controller.catalog = web.Response(status=503)
    form = await save(controller.url, flow=form)
    assert form["errors"] == {"inky_url": "inky_unavailable"}
    controller.catalog = None
    assert (await save(controller.url, flow=form))[
        "type"
    ] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(image_id).state == "2026-01-03T11:00:00+00:00"
    assert "Inky Bird" in hass.states.get(image_id).attributes["attribution"]
    picture_url = hass.states.get(image_id).attributes["entity_picture"]
    assert picture_url.startswith(f"/api/image_proxy/{image_id}?")
    assert all(path == "/v1/catalog" for path in controller.requests)
    browser = await aiohttp_client(hass.http.app)
    async with browser.get(f"/api/image_proxy/{image_id}") as response:
        assert response.status == 403
    async with browser.get(picture_url) as response:
        assert response.status == 200
        assert response.content_type == "image/png"
        assert await response.read() == PNG

    image_started = asyncio.Event()
    finish_image = asyncio.Event()
    original = entry.runtime_data.inky.async_read_portrait

    async def delayed_image(portrait):
        image_started.set()
        await finish_image.wait()
        return await original(portrait)

    monkeypatch.setattr(entry.runtime_data.inky, "async_read_portrait", delayed_image)
    pending_image = asyncio.create_task(async_get_image(hass, image_id))
    try:
        await asyncio.wait_for(image_started.wait(), timeout=2)
        portal.birdnet_online = False
        await entry.runtime_data.async_refresh()
    finally:
        finish_image.set()
    with pytest.raises(HomeAssistantError, match="Unable to get image"):
        await pending_image
    assert hass.states.get(image_id).state == "unavailable"
    assert "wikipedia_url" not in hass.states.get(bird_id).attributes
    with pytest.raises(HomeAssistantError, match="Unable to get image"):
        await async_get_image(hass, image_id)

    portal.birdnet_online = True
    controller.catalog = web.Response(status=503)
    now += 301
    await entry.runtime_data.async_refresh()
    assert hass.states.get(image_id).state == "unavailable"
    assert hass.states.get(bird_id).state == "Black-capped Chickadee"
    assert "wikipedia_url" in hass.states.get(bird_id).attributes

    portal.detections[0]["scientificName"] = ""
    portal.detections[0]["commonName"] = "Bird (call) & song"
    await entry.runtime_data.async_refresh()
    fallback = hass.states.get(bird_id).attributes["wikipedia_url"]
    assert URL(fallback).query["search"] == "Bird (call) & song"
    assert "%28call%29" in fallback and "%26" in fallback

    assert (await save(controller.url, minimum=90))[
        "type"
    ] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(bird_id).state == "unknown"
    assert "wikipedia_url" not in hass.states.get(bird_id).attributes
    assert hass.states.get(image_id).state == "unavailable"
    assert (await save(None))["type"] is FlowResultType.CREATE_ENTRY
    assert (
        hass.states.get(image_id) is None
        or hass.states.get(image_id).state == "unavailable"
    )
    assert "wikipedia_url" in hass.states.get(bird_id).attributes
