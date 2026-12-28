"""Exercise a Terra config entry in Home Assistant."""

import shutil
from collections import Counter
from pathlib import Path

import pytest
from aiohttp import web
from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.network import async_get_adapters
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType


@pytest.mark.asyncio
async def test_ui_setup_creates_and_unloads_sensors(tmp_path, aiohttp_server):
    logins = 0
    reads = Counter()
    failed_endpoint = None
    telemetry = {
        "hardware": {
            "state": "ok",
            "current": {
                "temperatureC": 42.5,
                "cpuPercent": 0,
                "memoryPercent": 14.5,
                "uptimeSeconds": 120,
            },
        },
        "storage": {"volume": {"state": "ok", "freeBytes": 1024, "usedBytes": 512}},
        "audio": {
            "state": "ok",
            "current": {"leftRmsDbfs": -36, "rightRmsDbfs": -40, "clippingPercent": 0},
        },
        "gps": {"state": "no_fix", "current": None},
        "radio": {
            "receivers": {
                "radio24": {"state": "idle", "validFrames": 0},
                "radio434": {"state": "ok", "validFrames": 15},
            }
        },
        "network": {
            "state": "connected",
            "reachability": {"internet": "reachable"},
            "wifi": {"signalDbm": -63, "linkMbps": 72},
        },
    }

    async def login(request):
        nonlocal logins
        logins += 1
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

    async def read_telemetry(request):
        assert request.cookies.get("session") == "test-session"
        endpoint = request.match_info["endpoint"]
        reads[endpoint] += 1
        if endpoint == failed_endpoint:
            return web.Response(status=503)
        return web.json_response(telemetry[endpoint])

    app = web.Application()
    app.router.add_post("/api/portal/session", login)
    app.router.add_get("/api/portal/overview", overview)
    app.router.add_get("/api/portal/{endpoint}", read_telemetry)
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
        states = hass.states
        cpu = states.get("sensor.backyard_cpu_temperature")
        assert cpu.state == "42.5"
        assert cpu.attributes["unit_of_measurement"] == "°C"
        assert float(states.get("sensor.backyard_cpu_usage").state) == 0
        assert float(states.get("sensor.backyard_free_storage").state) == 1024
        assert float(states.get("sensor.backyard_left_audio_level_rms").state) == -36
        assert states.get("sensor.backyard_gps_satellites").state == "unknown"
        assert states.get("sensor.backyard_434_mhz_valid_radio_frames").state == "15"
        assert float(states.get("sensor.backyard_wi_fi_signal_strength").state) == -63
        assert reads == Counter(dict.fromkeys(telemetry, 1))

        failed_endpoint = "audio"
        telemetry["gps"]["current"] = {"satellites": 8}
        await entry.runtime_data.async_refresh()
        assert states.get("sensor.backyard_left_audio_level_rms").state == "unavailable"
        assert states.get("sensor.backyard_gps_satellites").state == "8"
        assert states.get("sensor.backyard_health").state == "ok"

        failed_endpoint = None
        await entry.runtime_data.async_refresh()
        assert float(states.get("sensor.backyard_left_audio_level_rms").state) == -36
        assert reads == Counter(dict.fromkeys(telemetry, 3))
        assert logins == 2  # One for config validation and one for the polling session.

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.NOT_LOADED
        assert hass.states.get("sensor.backyard_health").state == "unavailable"
    finally:
        await hass.async_stop(force=True)
