"""The Blackmagic Videohub integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady

from .videohub import VideohubClient, VideohubError

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type VideohubConfigEntry = ConfigEntry[VideohubClient]


async def async_setup_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> bool:
    """Set up a Videohub from a config entry."""
    client = VideohubClient(entry.data[CONF_HOST], entry.data[CONF_PORT])

    try:
        await client.async_start()
    except VideohubError as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.runtime_data = client

    # The port count only changes when a different chassis is attached to the
    # server; the entity set is built once, so reload when that happens.
    layout = (client.state.video_inputs, client.state.video_outputs)

    @callback
    def _check_layout() -> None:
        if (client.state.video_inputs, client.state.video_outputs) != layout:
            _LOGGER.info("Videohub layout changed, reloading %s", entry.title)
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(client.add_listener(_check_layout))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.async_stop()
    return unloaded
