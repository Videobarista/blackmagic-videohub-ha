"""Diagnostics support for the Blackmagic Videohub integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from . import VideohubConfigEntry

# Labels are operational names a user chose, but the address identifies the
# network this runs on, so it is redacted like any other host.
TO_REDACT = {CONF_HOST, "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VideohubConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    client = entry.runtime_data
    return {
        "entry": async_redact_data(
            {
                "data": dict(entry.data),
                "options": dict(entry.options),
                "unique_id": entry.unique_id,
            },
            TO_REDACT,
        ),
        "connected": client.connected,
        "monitor_only": client.monitor_only,
        "device_message": client.device_message,
        # The unique id is the chassis' MAC address on the firmware seen so far.
        "state": async_redact_data(asdict(client.state), TO_REDACT),
    }
