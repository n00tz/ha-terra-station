"""Exercise a Terra config entry in Home Assistant."""

import shutil
from pathlib import Path

import pytest
from aiohttp import web
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.network import async_get_adapters
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType


@pytest.mark.asyncio
async def test_ui_setup_creates_and_unloads_sensors(tmp_path, aiohttp_server):
    async def login(request):
        response = web.json_response({"authenticated": True})
        response.set_cookie("session", "test-session")
        return response

    async def overview(request):
        assert request.cookies.get("session") == "test-session"
        return web.json_response(
            {
                "station": {"id": "test-station", "name": "Backyard"},
                "overall": "ok",
                "recentBirds": [
                    {"title": "Chickadee", "occurredAt": "2026-01-03T11:00:00Z"}
                ],
            }
        )

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    server = await aiohttp_server(app)

    shutil.copytree(
        Path(__file__).resolve().parents[1] / "custom_components",
        tmp_path / "custom_components",
    )
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    try:
        assert await bootstrap.async_load_base_functionality(hass)
        await async_get_adapters(hass)
        form = await hass.config_entries.flow.async_init(
            "terra", context={"source": config_entries.SOURCE_USER}
        )
        assert form["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"],
            {"portal_url": str(server.make_url("/")), "password": "test-password"},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert hass.states.get("sensor.backyard_health").state == "ok"
        assert hass.states.get("sensor.backyard_latest_bird").state == "Chickadee"
        assert (
            hass.states.get("sensor.backyard_latest_bird_detected_at").state
            == "2026-01-03T11:00:00+00:00"
        )
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.NOT_LOADED
        assert hass.states.get("sensor.backyard_health").state == "unavailable"
    finally:
        await hass.async_stop(force=True)
