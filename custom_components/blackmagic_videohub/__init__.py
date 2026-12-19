"""The Blackmagic Videohub integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.storage import Store

from .const import (
    CONF_MONITOR_ONLY,
    DEFAULT_MONITOR_ONLY,
    DOMAIN,
    STORAGE_VERSION,
)
from .videohub import VideohubClient, VideohubConnectionError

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
    client = VideohubClient(
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        monitor_only=entry.options.get(CONF_MONITOR_ONLY, DEFAULT_MONITOR_ONLY),
    )

    # The chassis layout decides which entities exist. Caching it means a
    # Videohub that is switched off comes back as "unavailable" instead of
    # "Failed to set up", which matters in a rack that is powered down nightly.
    store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    stored = await store.async_load()

    try:
        await client.async_start()
    except VideohubConnectionError as err:
        if not stored:
            # Nothing cached yet, so there is no layout to build entities from.
            await client.async_stop()
            raise ConfigEntryNotReady(str(err)) from err
        _LOGGER.info(
            "Videohub at %s is not reachable (%s); setting it up from the last "
            "known layout, entities stay unavailable until it is back",
            client.host,
            err,
        )
        client.state.apply_layout(stored)
        await client.async_start_offline()

    entry.runtime_data = client

    if client.connected:
        _async_adopt_unique_id(hass, entry, client)
        layout = client.state.layout()
        if layout != stored:
            await store.async_save(layout)

    known = _structure(client)

    @callback
    def _check_layout() -> None:
        """Reload when the server reports a different chassis."""
        if not client.connected:
            return
        current = _structure(client)
        if current != known:
            _LOGGER.info(
                "Videohub at %s reports a different layout; reloading its entities",
                client.host,
            )
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(client.add_listener(_check_layout))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if client.connected:
        await store.async_save(client.state.layout())

    return True


async def async_unload_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> None:
    """Drop the cached layout when the Videohub is removed."""
    store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    await store.async_remove()


async def _async_options_updated(hass: HomeAssistant, entry: VideohubConfigEntry) -> None:
    """Reload when the options change, since they decide the entity set."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_adopt_unique_id(
    hass: HomeAssistant, entry: VideohubConfigEntry, client: VideohubClient
) -> None:
    """Key an entry on the chassis' own id once the firmware reports one.

    Entries made before 0.3.0, or for firmware without a unique id, are keyed
    on the address. Switching to the device's id means a later IP change is
    recognised as the same Videohub instead of becoming a new one.
    """
    unique_id = client.state.unique_id
    if not unique_id or entry.unique_id == unique_id:
        return
    if entry.unique_id not in (None, entry.data.get(CONF_HOST)):
        return  # Already keyed on a device id; never re-key silently.
    if hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id):
        return  # Another entry already owns this chassis.
    _LOGGER.debug("Keying the Videohub at %s on its unique id", client.host)
    hass.config_entries.async_update_entry(entry, unique_id=unique_id)


@callback
def _structure(client: VideohubClient) -> tuple:
    """Return the part of the layout that decides which entities exist."""
    return (
        client.state.video_inputs,
        client.state.video_outputs,
        tuple(client.state.usable_outputs()),
    )
