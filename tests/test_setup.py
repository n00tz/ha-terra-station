"""Exercise a Terra config entry in Home Assistant."""

import logging
import shutil
from collections import Counter
from pathlib import Path

import pytest
from aiohttp import web
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.components.network import async_get_adapters
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry

from custom_components.terra.diagnostics import async_get_config_entry_diagnostics


@pytest.mark.asyncio
async def test_ui_setup_creates_and_unloads_sensors(tmp_path, aiohttp_server, caplog):
    logins = 0
    reads = Counter()
    failed_endpoint = None
    birdnet_queries = []
    detections = [
        {
            "id": "sparrow-1",
            "commonName": "Sparrow",
            "scientificName": "Passer domesticus",
            "confidence": 0.4999,
            "detectedAt": "2026-01-03T11:30:00Z",
        },
        {
            "id": "chickadee-1",
            "commonName": "Chickadee",
            "scientificName": "Poecile atricapillus",
            "confidence": 0.5,
            "detectedAt": "2026-01-03T11:00:00Z",
        },
        {
            "id": "chickadee-2",
            "commonName": "Chickadee",
            "scientificName": "Poecile atricapillus",
            "confidence": 0.5,
            "detectedAt": "2026-01-03T10:45:00Z",
        },
        {
            "id": "nuthatch-1",
            "commonName": "Nuthatch",
            "scientificName": "Sitta carolinensis",
            "confidence": 0.75,
            "detectedAt": "2026-01-03T10:30:00Z",
        },
    ]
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
        "storage": {
            "volume": {
                "state": "ok",
                "freeBytes": 28_750_000_000,
                "usedBytes": 3_125_000_000,
            }
        },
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
                "station": {
                    "id": "test-station",
                    "name": "Backyard",
                    "firmwareVersion": "4.36",
                    "portalVersion": "3.0.0",
                },
                "overall": "ok",
                "recentBirds": [
                    {"title": "Sparrow", "occurredAt": "2026-01-03T11:30:00Z"}
                ],
            }
        )

    async def read_birdnet(request):
        assert request.cookies.get("session") == "test-session"
        assert request.query["range"] == "day"
        assert request.query["limit"] == "50"
        threshold = float(request.query["minConfidence"])
        birdnet_queries.append(threshold)
        if failed_endpoint == "birdnet":
            return web.Response(status=503)
        allowed = [row for row in detections if row["confidence"] >= threshold]
        offset = int(request.query.get("cursor", "0"))
        more = len(allowed) > offset + 2
        return web.json_response(
            {
                "health": {"state": "ok"},
                "summary": {
                    "total": len(allowed),
                    "uniqueSpecies": len({row["scientificName"] for row in allowed}),
                },
                "detections": allowed[offset : offset + 2],
                "hasMore": more,
                "nextCursor": str(offset + 2) if more else None,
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
    app.router.add_get("/api/portal/birdnet", read_birdnet)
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
        hass.auth = await auth.auth_manager_from_config(hass, [], [])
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
        assert entry.unique_id == "test-station"
        registry = entity_registry.async_get(hass)
        assert (
            registry.async_get_entity_id("sensor", "terra", "test-station_latest_bird")
            == "sensor.backyard_latest_bird"
        )
        states = hass.states
        assert states.get("sensor.backyard_health").state == "ok"
        assert birdnet_queries == [0.5, 0.5]
        assert states.get("sensor.backyard_latest_bird").state == "Chickadee"
        assert (
            states.get("sensor.backyard_latest_bird_detected_at").state
            == "2026-01-03T11:00:00+00:00"
        )
        assert float(states.get("sensor.backyard_latest_bird_confidence").state) == 50
        assert states.get("sensor.backyard_birdnet_detections_24_h").state == "3"
        assert states.get("sensor.backyard_birdnet_unique_species_24_h").state == "2"
        history_id = "sensor.backyard_birdnet_detection_history"
        history = states.get(history_id)
        assert history.state == "3"
        assert history.attributes["history_complete"] is True
        assert [
            (row["name"], row["detected_at"], row["confidence"])
            for row in history.attributes["detections"]
        ] == [
            ("Chickadee", "2026-01-03T11:00:00+00:00", 50),
            ("Chickadee", "2026-01-03T10:45:00+00:00", 50),
            ("Nuthatch", "2026-01-03T10:30:00+00:00", 75),
        ]
        cpu = states.get("sensor.backyard_cpu_temperature")
        assert cpu.state == "42.5"
        assert cpu.attributes["unit_of_measurement"] == "°C"
        assert float(states.get("sensor.backyard_cpu_usage").state) == 0
        for storage_id, expected_gb in (
            ("sensor.backyard_free_storage", 28.75),
            ("sensor.backyard_used_storage", 3.125),
        ):
            storage = states.get(storage_id)
            assert float(storage.state) == expected_gb
            assert storage.attributes["unit_of_measurement"] == "GB"
            assert (
                registry.async_get(storage_id).options["sensor"][
                    "suggested_display_precision"
                ]
                == 2
            )
        assert float(states.get("sensor.backyard_left_audio_level_rms").state) == -36
        assert states.get("sensor.backyard_gps_satellites").state == "unknown"
        assert states.get("sensor.backyard_434_mhz_radio_status").state == "ok"
        for key in ("uptime", "radio_24_frames", "radio_434_frames"):
            disabled_id = registry.async_get_entity_id(
                "sensor", "terra", f"test-station_{key}"
            )
            assert (
                registry.async_get(disabled_id).disabled_by
                is entity_registry.RegistryEntryDisabler.INTEGRATION
            )
            assert states.get(disabled_id) is None
        assert float(states.get("sensor.backyard_wi_fi_signal_strength").state) == -63
        assert reads == Counter(dict.fromkeys(telemetry, 1))

        failed_endpoint = "audio"
        telemetry["gps"]["current"] = {"satellites": 8}
        with caplog.at_level(
            logging.INFO, logger="custom_components.terra.coordinator"
        ):
            for _ in range(2):
                await entry.runtime_data.async_refresh()
            assert (
                states.get("sensor.backyard_left_audio_level_rms").state
                == "unavailable"
            )
            assert states.get("sensor.backyard_gps_satellites").state == "8"
            assert states.get("sensor.backyard_health").state == "ok"

            failed_endpoint = None
            for _ in range(2):
                await entry.runtime_data.async_refresh()
            assert (
                float(states.get("sensor.backyard_left_audio_level_rms").state) == -36
            )
        assert [
            record.getMessage()
            for record in caplog.records
            if record.name == "custom_components.terra.coordinator"
        ] == [
            "Terra Station endpoints unavailable: audio",
            "Terra Station endpoints recovered: audio",
        ]
        assert reads == Counter(dict.fromkeys(telemetry, 5))
        assert logins == 2  # One for config validation and one for the polling session.

        used_storage_id = "sensor.backyard_used_storage"
        registry.async_update_entity_options(
            used_storage_id, "sensor", {"unit_of_measurement": "B"}
        )
        await hass.async_block_till_done()
        used_storage = states.get(used_storage_id)
        assert float(used_storage.state) == 3_125_000_000
        assert used_storage.attributes["unit_of_measurement"] == "B"

        for minimum in (70, 100):
            options = await hass.config_entries.options.async_init(entry.entry_id)
            saved = await hass.config_entries.options.async_configure(
                options["flow_id"], {"minimum_confidence": minimum}
            )
            assert saved["type"] is FlowResultType.CREATE_ENTRY
            await hass.async_block_till_done()
            assert birdnet_queries[-1] == minimum / 100
            if minimum == 70:
                assert states.get(history_id).state == "1"
                assert (
                    states.get(history_id).attributes["detections"][0]["name"]
                    == "Nuthatch"
                )
                assert states.get("sensor.backyard_latest_bird").state == "Nuthatch"
                assert (
                    states.get("sensor.backyard_birdnet_detections_24_h").state == "1"
                )
            else:
                assert states.get(history_id).state == "0"
                assert states.get(history_id).attributes["history_complete"] is True
                assert states.get("sensor.backyard_latest_bird").state == "unknown"
                assert (
                    states.get("sensor.backyard_latest_bird_detected_at").state
                    == "unknown"
                )
                assert (
                    states.get("sensor.backyard_birdnet_detections_24_h").state == "0"
                )

        failed_endpoint = "birdnet"
        await entry.runtime_data.async_refresh()
        assert states.get("sensor.backyard_latest_bird").state == "unavailable"
        assert states.get(history_id).state == "unavailable"
        assert states.get("sensor.backyard_health").state == "ok"
        assert (
            states.get("sensor.backyard_birdnet_detections_24_h").state == "unavailable"
        )

        assert await async_get_config_entry_diagnostics(hass, entry) == {
            "firmware": "4.36",
            "portal_version": "3.0.0",
            "minimum_confidence": 100,
            "last_update_success": True,
            "last_successful_poll": {
                "telemetry_endpoints": sorted(telemetry),
                "birdnet_available": False,
            },
        }

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert entry.state is config_entries.ConfigEntryState.NOT_LOADED
        assert hass.states.get("sensor.backyard_health").state == "unavailable"
    finally:
        await hass.async_stop(force=True)
