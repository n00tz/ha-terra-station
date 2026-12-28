"""Check that Home Assistant serves Terra's packaged brand images locally."""

import struct
from collections import deque

import pytest
from aiohttp.test_utils import make_mocked_request
from homeassistant.components.brands import BrandsIntegrationView
from homeassistant.components.brands.const import DOMAIN
from homeassistant.components.http.const import KEY_AUTHENTICATED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "size"), [("icon.png", 256), ("icon@2x.png", 512), ("logo.png", 256)]
)
async def test_packaged_brand_assets(hass, monkeypatch, name, size):
    async def reject_cdn(*args, **kwargs):
        pytest.fail("The Terra brand image was not served from the local package")

    monkeypatch.setattr(BrandsIntegrationView, "_serve_from_cache_or_cdn", reject_cdn)
    hass.data[DOMAIN] = deque(["test-brand-token"])
    request = make_mocked_request("GET", f"/api/brands/integration/terra/{name}")
    request[KEY_AUTHENTICATED] = True
    response = await BrandsIntegrationView(hass).get(request, "terra", name)
    assert response.status == 200
    assert response.content_type == "image/png"
    assert response.body.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack_from(">II", response.body, 16) == (size, size)
