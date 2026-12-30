"""The Blackmagic Videohub integration."""

from __future__ import annotations

from collections.abc import Callable
import logging

import voluptuous as vol

from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    issue_registry as ir,
    service,
)
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_INPUT,
    CONF_MONITOR_ONLY,
    DEFAULT_MONITOR_ONLY,
    DOMAIN,
    ISSUE_FIRMWARE_UPDATE,
    LABEL_RELOAD_DELAY,
    SERVICE_FORCE_UNLOCK,
    SERVICE_REFRESH,
    SERVICE_ROUTE,
    STORAGE_VERSION,
)
from .videohub import PRESENT_NEEDS_UPDATE, VideohubClient, VideohubConnectionError

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type VideohubConfigEntry = ConfigEntry[VideohubClient]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions once, whether or not a Videohub is set up yet.

    Registering them here, rather than per entry, means an automation that
    calls an action while no Videohub is loaded gets a clear error instead of
    "action not found". None of them is limited to administrators: routing,
    refreshing and releasing a lock are everyday operation of a router.
    """
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_ROUTE,
        entity_domain=SELECT_DOMAIN,
        schema={vol.Required(ATTR_INPUT): cv.string},
        func="async_route_source",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_REFRESH,
        entity_domain=SELECT_DOMAIN,
        schema=None,
        func="async_refresh_state",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_FORCE_UNLOCK,
        entity_domain=SWITCH_DOMAIN,
        schema=None,
        func="async_force_unlock",
    )
    return True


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
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"host": client.host, "error": str(err)},
            ) from err
        # One line now; the reconnect loop stays quiet until the hub is back.
        _LOGGER.info(
            "Videohub at %s is not reachable (%s); setting it up from the last "
            "known layout, entities stay unavailable until it is back",
            client.host,
            err,
        )
        client.state.apply_layout(stored)
        await client.async_start_offline()

    entry.runtime_data = client

    known_structure = _structure(client)
    known_labels = _output_labels(client)
    saved_layout = stored
    cancel_label_reload: Callable[[], None] | None = None

    @callback
    def _async_reload_for_labels(_now: object) -> None:
        nonlocal cancel_label_reload
        cancel_label_reload = None
        _LOGGER.debug("Output labels on %s changed; renaming its entities", client.host)
        hass.config_entries.async_schedule_reload(entry.entry_id)

    @callback
    def _async_on_update() -> None:
        """Follow what the Videohub reports."""
        nonlocal cancel_label_reload, saved_layout
        _async_sync_repair_issue(hass, entry, client)
        if not client.connected:
            return
        _async_adopt_unique_id(hass, entry, client)

        layout = client.state.layout()
        if layout != saved_layout:
            saved_layout = layout
            hass.async_create_task(store.async_save(layout))

        if _structure(client) != known_structure:
            _LOGGER.info(
                "Videohub at %s reports a different layout; reloading its entities",
                client.host,
            )
            hass.config_entries.async_schedule_reload(entry.entry_id)
            return

        # Entity names come from the output labels and are fixed when an
        # entity is created, so a renamed output means recreating them.
        if _output_labels(client) != known_labels:
            if cancel_label_reload is not None:
                cancel_label_reload()
            cancel_label_reload = async_call_later(
                hass, LABEL_RELOAD_DELAY, _async_reload_for_labels
            )

    @callback
    def _async_cancel_label_reload() -> None:
        if cancel_label_reload is not None:
            cancel_label_reload()

    entry.async_on_unload(client.add_listener(_async_on_update))
    entry.async_on_unload(_async_cancel_label_reload)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    _async_on_update()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: VideohubConfigEntry) -> None:
    """Drop the cached layout and any repair issue when the Videohub is removed."""
    store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    await store.async_remove()
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_FIRMWARE_UPDATE}_{entry.entry_id}")


async def _async_options_updated(hass: HomeAssistant, entry: VideohubConfigEntry) -> None:
    """Reload when the options change, since they decide the entity set."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_sync_repair_issue(
    hass: HomeAssistant, entry: VideohubConfigEntry, client: VideohubClient
) -> None:
    """Raise a repair issue while the Videohub needs a firmware update.

    That is the one state a user has to fix by hand: the server answers, but
    refuses Ethernet control until the chassis firmware is updated. The issue
    disappears by itself once the Videohub reports it is ready.
    """
    issue_id = f"{ISSUE_FIRMWARE_UPDATE}_{entry.entry_id}"
    if client.connected and client.state.present == PRESENT_NEEDS_UPDATE:
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_FIRMWARE_UPDATE,
            translation_placeholders={"name": entry.title},
        )
    elif client.connected:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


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


@callback
def _output_labels(client: VideohubClient) -> tuple[str, ...]:
    """Return the output labels, which name the entities."""
    return tuple(client.state.output_label(index) for index in client.state.usable_outputs())
