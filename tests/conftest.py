"""Shared Home Assistant runtime for Terra integration tests."""

import shutil
from pathlib import Path

import pytest_asyncio
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.components.network import async_get_adapters
from homeassistant.core import HomeAssistant


@pytest_asyncio.fixture
async def hass(tmp_path):
    """Load the custom integration into an isolated Home Assistant instance."""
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
        yield hass
    finally:
        await hass.async_stop(force=True)
