"""Config flow for the Blackmagic Videohub integration."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_HIDE_DEFAULT_INPUTS,
    CONF_LOCK_SWITCHES,
    CONF_MONITOR_ONLY,
    DEFAULT_HIDE_DEFAULT_INPUTS,
    DEFAULT_LOCK_SWITCHES,
    DEFAULT_MONITOR_ONLY,
    DOMAIN,
)
from .videohub import DEFAULT_PORT, VideohubClient, VideohubError

# A hostname label per RFC 1123: letters, digits and hyphens, not leading or
# trailing a hyphen. Anything else is a typo or an injection attempt.
_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\.?$"
)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): cv.string,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
    }
)


def valid_host(host: str) -> str | None:
    """Return a cleaned host, or None when it is not an address or hostname."""
    cleaned = host.strip().strip("[]")
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        pass
    if _HOSTNAME.match(cleaned):
        return cleaned.rstrip(".")
    return None


class VideohubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Videohub."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = valid_host(user_input[CONF_HOST])
            port = user_input[CONF_PORT]
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            else:
                # The same address twice needs no connection to refuse.
                self._async_abort_entries_match({CONF_HOST: host, CONF_PORT: port})
                probe = await _async_probe(host, port)
                if probe.error:
                    errors["base"] = probe.error
                else:
                    # Newer firmware names the chassis itself; older firmware
                    # does not, and then the address is the identity.
                    await self.async_set_unique_id(probe.unique_id or host)
                    # A known hub at a new address: follow it, no duplicate.
                    # The new address answered with that id, so it is confirmed.
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                    return self.async_create_entry(
                        title=probe.title, data={CONF_HOST: host, CONF_PORT: port}
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address of a Videohub that already exists."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            host = valid_host(user_input[CONF_HOST])
            port = user_input[CONF_PORT]
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            else:
                probe = await _async_probe(host, port)
                keyed_on_device = entry.unique_id not in (None, entry.data.get(CONF_HOST))
                new_id = probe.unique_id or host
                if probe.error:
                    errors["base"] = probe.error
                elif keyed_on_device and probe.unique_id and probe.unique_id != entry.unique_id:
                    # Another chassis answered: reconfiguring would quietly
                    # point these entities at a different router.
                    errors["base"] = "wrong_device"
                else:
                    other = self.hass.config_entries.async_entry_for_domain_unique_id(
                        DOMAIN, new_id
                    )
                    if other is not None and other.entry_id != entry.entry_id:
                        return self.async_abort(reason="already_configured")
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=new_id,
                        data_updates={CONF_HOST: host, CONF_PORT: port},
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input or dict(entry.data)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> VideohubOptionsFlow:
        """Return the options flow."""
        return VideohubOptionsFlow()


class VideohubOptionsFlow(OptionsFlow):
    """Handle the options, which decide what entities exist."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_MONITOR_ONLY,
                    default=options.get(CONF_MONITOR_ONLY, DEFAULT_MONITOR_ONLY),
                ): cv.boolean,
                vol.Optional(
                    CONF_LOCK_SWITCHES,
                    default=options.get(CONF_LOCK_SWITCHES, DEFAULT_LOCK_SWITCHES),
                ): cv.boolean,
                vol.Optional(
                    CONF_HIDE_DEFAULT_INPUTS,
                    default=options.get(CONF_HIDE_DEFAULT_INPUTS, DEFAULT_HIDE_DEFAULT_INPUTS),
                ): cv.boolean,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)


@dataclass
class ProbeResult:
    """What one test connection to a Videohub Server found."""

    title: str
    unique_id: str | None
    error: str | None


async def _async_probe(host: str, port: int) -> ProbeResult:
    """Connect once to see whether this really is a Videohub Server."""
    client = VideohubClient(host, port, monitor_only=True)
    result = ProbeResult(title="Videohub", unique_id=None, error=None)
    try:
        await client.async_start()
    except VideohubError:
        result.error = "cannot_connect"
    else:
        result.title = client.state.display_name
        result.unique_id = client.state.unique_id
        if not client.state.device_present:
            result.error = "no_device"
    finally:
        await client.async_stop()
    return result
