"""Set up a Terra Station using its existing local portal password."""

import re
from typing import cast

import voluptuous as vol
from aiohttp import CookieJar, DummyCookieJar
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowContext,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from yarl import URL

from .api import (
    Overview,
    TerraAuthError,
    TerraClient,
    TerraError,
    async_probe_portal,
    portal_origin,
)
from .const import (
    CONF_DISCOVERY_MAC,
    CONF_INKY_URL,
    CONF_MIN_CONFIDENCE,
    CONF_PORTAL_URL,
    DOMAIN,
    TerraPortalData,
    inky_url,
    minimum_confidence,
)
from .coordinator import TerraConfigEntry
from .inky import InkyBirdClient, controller_origin

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
PORTAL_HTTP_PORT = 80
WORKSTATION_NAME = re.compile(
    r"(terra(?:-\d+)?) \[((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\]\._workstation\._tcp\.local\.",
    re.IGNORECASE,
)


class TerraFlowContext(ConfigFlowContext, total=False):
    """Track an in-progress discovery by its announced hardware address."""

    discovery_mac: str


class TerraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle UI setup and password changes."""

    _discovered_url: str
    _discovered_mac: str
    context: TerraFlowContext

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: TerraConfigEntry) -> OptionsFlowWithReload:
        """Offer a per-station BirdNET confidence threshold."""
        return TerraOptionsFlow()

    async def _validate(self, url: str, password: str) -> Overview:
        session = async_create_clientsession(
            self.hass, auto_cleanup=False, cookie_jar=CookieJar(unsafe=True)
        )
        try:
            return await TerraClient(
                session, portal_origin(url), password
            ).async_overview()
        finally:
            session.detach()

    async def async_step_user(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Set up a station by URL and password."""
        return await self._async_portal_form("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Validate a new URL and password for the same station."""
        return await self._async_portal_form("reconfigure", user_input)

    async def _async_portal_form(
        self, step_id: str, user_input: dict[str, str] | None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry() if step_id == "reconfigure" else None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                overview = await self._validate(
                    user_input[CONF_PORTAL_URL], user_input[CONF_PASSWORD]
                )
            except ValueError:
                errors[CONF_PORTAL_URL] = "invalid_url"
            except TerraAuthError:
                errors["base"] = "invalid_auth"
            except TerraError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(
                    overview.station_id, raise_on_progress=False
                )
                data = {
                    CONF_PORTAL_URL: str(portal_origin(user_input[CONF_PORTAL_URL])),
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                if entry is not None:
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(entry, data=data)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=overview.name, data=data)
        schema = vol.Schema(
            {vol.Required(CONF_PORTAL_URL): str, vol.Required(CONF_PASSWORD): PASSWORD}
        )
        if entry is not None:
            schema = self.add_suggested_values_to_schema(
                schema,
                {CONF_PORTAL_URL: cast(TerraPortalData, entry.data)[CONF_PORTAL_URL]},
            )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Verify the workstation advertises the Terra portal before offering setup."""
        match = WORKSTATION_NAME.fullmatch(discovery_info.name)
        if match is None or discovery_info.hostname.rstrip(".").lower() != (
            f"{match[1].lower()}.local"
        ):
            return self.async_abort(reason="not_terra_station")
        # The workstation service advertises its own port, not the HTTP portal port.
        origin = URL.build(
            scheme="http", host=discovery_info.host, port=PORTAL_HTTP_PORT
        )
        self._discovered_url = str(origin)
        self._discovered_mac = match[2].lower()
        context = {"discovery_mac": self._discovered_mac}
        if self._async_in_progress(include_uninitialized=True, match_context=context):
            return self.async_abort(reason="already_in_progress")
        self.context["discovery_mac"] = self._discovered_mac

        self._async_abort_entries_match({CONF_PORTAL_URL: self._discovered_url})
        session = async_create_clientsession(
            self.hass, auto_cleanup=False, cookie_jar=DummyCookieJar()
        )
        try:
            is_portal = await async_probe_portal(session, origin)
        finally:
            session.detach()
        if not is_portal:
            return self.async_abort(reason="not_terra_station")
        for entry in self._async_current_entries():
            if entry.data.get(CONF_DISCOVERY_MAC) == self._discovered_mac:
                await self.async_set_unique_id(entry.unique_id)
                self._abort_if_unique_id_configured(
                    updates={CONF_PORTAL_URL: self._discovered_url}
                )
        self.context["title_placeholders"] = {
            "name": discovery_info.hostname.rstrip(".")
        }
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Bind the discovered network identity only after an authenticated setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_PORTAL_URL: self._discovered_url,
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_DISCOVERY_MAC: self._discovered_mac,
            }
            try:
                overview = await self._validate(
                    data[CONF_PORTAL_URL], data[CONF_PASSWORD]
                )
            except TerraAuthError:
                errors["base"] = "invalid_auth"
            except TerraError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(overview.station_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=overview.name, data=data)
        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            description_placeholders={"portal_url": self._discovered_url},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, object]
    ) -> ConfigFlowResult:
        """Handle a rejected station password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Verify and save the replacement password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                overview = await self._validate(
                    cast(TerraPortalData, entry.data)[CONF_PORTAL_URL],
                    user_input[CONF_PASSWORD],
                )
            except TerraAuthError:
                errors["base"] = "invalid_auth"
            except TerraError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(overview.station_id)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            errors=errors,
        )


class TerraOptionsFlow(OptionsFlowWithReload):
    """Configure BirdNET filtering and optional Inky Bird artwork."""

    @property
    def config_entry(self) -> TerraConfigEntry:
        """Return the Terra entry managed by the Home Assistant options flow."""
        return cast(TerraConfigEntry, super().config_entry)

    async def async_step_init(
        self, user_input: dict[str, float | str] | None = None
    ) -> ConfigFlowResult:
        """Save the filter and check the controller before enabling artwork."""
        errors: dict[str, str] = {}
        saved_controller = controller = inky_url(self.config_entry.options)
        if user_input is not None:
            controller = cast(str, user_input.get(CONF_INKY_URL, "")).strip()
            if controller:
                try:
                    origin = controller_origin(controller)
                except ValueError:
                    errors[CONF_INKY_URL] = "invalid_inky_url"
                else:
                    controller = str(origin)
                    if controller != saved_controller:
                        session = async_create_clientsession(
                            self.hass, auto_cleanup=False, cookie_jar=DummyCookieJar()
                        )
                        try:
                            catalog = await InkyBirdClient(
                                session, origin
                            ).async_read_catalog()
                        finally:
                            session.detach()
                        if catalog is None:
                            errors[CONF_INKY_URL] = "inky_unavailable"
            if not errors:
                return self.async_create_entry(
                    data={
                        **self.config_entry.options,
                        **user_input,
                        CONF_INKY_URL: controller,
                    }
                )
        minimum = (
            user_input[CONF_MIN_CONFIDENCE]
            if user_input is not None
            else minimum_confidence(self.config_entry.options)
        )
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_MIN_CONFIDENCE, default=minimum
                        ): NumberSelector(
                            NumberSelectorConfig(
                                min=0,
                                max=100,
                                step=1,
                                mode=NumberSelectorMode.BOX,
                                unit_of_measurement="%",
                            )
                        ),
                        vol.Optional(CONF_INKY_URL): str,
                    }
                ),
                {CONF_INKY_URL: controller},
            ),
        )
