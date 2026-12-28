"""Set up a Terra Station using its existing local portal password."""

from typing import Any

import voluptuous as vol
from aiohttp import CookieJar
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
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

from .api import Overview, TerraAuthError, TerraClient, TerraError, portal_origin
from .const import CONF_MIN_CONFIDENCE, CONF_PORTAL_URL, DEFAULT_MIN_CONFIDENCE, DOMAIN

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class TerraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle UI setup and password changes."""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Offer a per-station BirdNET confidence threshold."""
        return TerraOptionsFlow()

    async def _validate(self, data: dict[str, Any]) -> Overview:
        session = async_create_clientsession(
            self.hass, auto_cleanup=False, cookie_jar=CookieJar(unsafe=True)
        )
        try:
            return await TerraClient(
                session, portal_origin(data[CONF_PORTAL_URL]), data[CONF_PASSWORD]
            ).async_overview()
        finally:
            session.detach()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up a station by URL and password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                overview = await self._validate(user_input)
            except ValueError:
                errors[CONF_PORTAL_URL] = "invalid_url"
            except TerraAuthError:
                errors["base"] = "invalid_auth"
            except TerraError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(overview.station_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=overview.name,
                    data={
                        **user_input,
                        CONF_PORTAL_URL: str(
                            portal_origin(user_input[CONF_PORTAL_URL])
                        ),
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PORTAL_URL): str,
                    vol.Required(CONF_PASSWORD): PASSWORD,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle a rejected station password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Verify and save the replacement password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                overview = await self._validate({**entry.data, **user_input})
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
    """Configure how Home Assistant filters BirdNET detections."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the minimum confidence as a percentage."""
        if user_input is not None:
            return self.async_create_entry(
                data={**self.config_entry.options, **user_input}
            )
        minimum = self.config_entry.options.get(
            CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MIN_CONFIDENCE, default=minimum): NumberSelector(
                        NumberSelectorConfig(
                            min=0,
                            max=100,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="%",
                        )
                    )
                }
            ),
        )
