"""Diagnostics support for the Blackmagic Videohub integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from . import VideohubConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VideohubConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    client = entry.runtime_data
    return {
        "connected": client.connected,
        "port": client.port,
        "state": asdict(client.state),
    }
