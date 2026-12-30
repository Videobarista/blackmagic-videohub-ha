"""Config flow for the Blackmagic Videohub integration."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import (
    CONF_HIDE_DEFAULT_INPUTS,
    CONF_LOCK_SWITCHES,
    CONF_MONITOR_ONLY,
    DEFAULT_HIDE_DEFAULT_INPUTS,
    DEFAULT_LOCK_SWITCHES,
    DEFAULT_MONITOR_ONLY,
    DOMAIN,
    ZEROCONF_TYPE_VIDEOHUB,
)
from .videohub import (
    DEFAULT_PORT,
    MAX_LABEL_LENGTH,
    VideohubClient,
    VideohubError,
    normalize_unique_id,
)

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


def _keyed_on_address(entry: ConfigEntry) -> bool:
    """Return True for an entry identified by its address, not by a device id."""
    return entry.unique_id in (None, entry.data.get(CONF_HOST))


@dataclass
class ProbeResult:
    """What one test connection to a Videohub Server found."""

    title: str
    model: str | None
    unique_id: str | None
    error: str | None


async def _async_probe(host: str, port: int) -> ProbeResult:
    """Connect once to see whether this really is a Videohub Server."""
    client = VideohubClient(host, port, monitor_only=True)
    result = ProbeResult(title="Videohub", model=None, unique_id=None, error=None)
    try:
        await client.async_start()
    except VideohubError:
        result.error = "cannot_connect"
    else:
        result.title = client.state.display_name
        result.model = client.state.model_name
        result.unique_id = client.state.unique_id
        if not client.state.device_present:
            result.error = "no_device"
    finally:
        await client.async_stop()
    return result


class VideohubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Videohub."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._discovered_host = ""
        self._discovered_port = DEFAULT_PORT
        self._discovered_name = "Videohub"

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

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Handle a Videohub that announced itself on the network.

        Home Assistant starts this step for two announcements (manifest.json):

        * _blackmagic._tcp with class Videohub, as Blackmagic devices announce
          themselves. It carries the unique id (the chassis' MAC address).
        * _videohub._tcp, which routers built into other products announce,
          such as an ATEM Constellation. It carries no TXT properties at all,
          so the router itself is asked who it is.

        Either way a known Videohub at a new address is updated in place
        instead of being offered again.
        """
        if discovery_info.ip_address.version != 4:
            return self.async_abort(reason="not_ipv4_address")
        host = str(discovery_info.ip_address)

        if discovery_info.type == ZEROCONF_TYPE_VIDEOHUB:
            port = discovery_info.port or DEFAULT_PORT
            if not 0 < port < 65536:
                return self.async_abort(reason="invalid_discovery_info")
            # Nothing to offer for an address that is already set up, and no
            # reason to connect to it at every announcement.
            self._async_abort_entries_match({CONF_HOST: host})
            probe = await _async_probe(host, port)
            if probe.error:
                return self.async_abort(reason=probe.error)
            unique_id = probe.unique_id or host
            name = probe.title
            built_in = "atem" in f"{probe.model or ''} {discovery_info.name}".lower()
        else:
            # The protocol port is fixed; the announced port belongs to the
            # device's own control service.
            port = DEFAULT_PORT
            unique_id = normalize_unique_id(discovery_info.properties.get("unique id"))
            if unique_id is None:
                return self.async_abort(reason="invalid_discovery_info")
            announced = str(discovery_info.properties.get("name", "")).strip()
            name = announced[:MAX_LABEL_LENGTH] or "Videohub"
            built_in = False

        # Hubs added by hand on firmware without a unique id, or before
        # discovery existed, are stored under their address. Move such an
        # entry to the device id, so it follows the hub from now on.
        if unique_id != host:
            for entry in self._async_current_entries(include_ignore=False):
                if _keyed_on_address(entry) and entry.data.get(CONF_HOST) == host:
                    self.hass.config_entries.async_update_entry(entry, unique_id=unique_id)
                    return self.async_abort(reason="already_configured")

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

        self._discovered_host = host
        self._discovered_port = port
        self._discovered_name = name
        self.context["title_placeholders"] = {"name": name}
        if built_in:
            return await self.async_step_zeroconf_confirm_built_in()
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether to add a discovered Videohub."""
        return await self._async_confirm("zeroconf_confirm", user_input)

    async def async_step_zeroconf_confirm_built_in(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether to add the router built into another product, such as an ATEM."""
        return await self._async_confirm("zeroconf_confirm_built_in", user_input)

    async def _async_confirm(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Confirm a discovered Videohub, then connect once before adding it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            probe = await _async_probe(self._discovered_host, self._discovered_port)
            if probe.error:
                errors["base"] = probe.error
            else:
                return self.async_create_entry(
                    title=probe.title,
                    data={CONF_HOST: self._discovered_host, CONF_PORT: self._discovered_port},
                )

        self._set_confirm_only()
        return self.async_show_form(
            step_id=step_id,
            description_placeholders={
                "name": self._discovered_name,
                "host": self._discovered_host,
            },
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
                new_id = probe.unique_id or host
                if probe.error:
                    errors["base"] = probe.error
                elif (
                    not _keyed_on_address(entry)
                    and probe.unique_id
                    and probe.unique_id != entry.unique_id
                ):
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
    def async_get_options_flow(config_entry: ConfigEntry) -> VideohubOptionsFlow:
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
