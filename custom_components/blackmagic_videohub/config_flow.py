"""Config flow for the Blackmagic Videohub integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT

from .const import DOMAIN
from .videohub import DEFAULT_PORT, VideohubClient, VideohubError

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
    }
)


class VideohubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Videohub."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()

            client = VideohubClient(host, user_input[CONF_PORT])
            title = "Videohub"
            try:
                await client.async_start()
            except VideohubError:
                errors["base"] = "cannot_connect"
            else:
                title = client.state.model_name or title
                if not client.state.device_present:
                    errors["base"] = "no_device"
            finally:
                await client.async_stop()

            if not errors:
                return self.async_create_entry(title=title, data=user_input)

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_SCHEMA, errors=errors
        )
