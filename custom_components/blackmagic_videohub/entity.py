"""Base entity for the Blackmagic Videohub integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import VideohubConfigEntry
from .const import DOMAIN, MANUFACTURER
from .videohub import VideohubClient


class VideohubEntity(Entity):
    """Common plumbing: device info, availability and push updates."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: VideohubConfigEntry) -> None:
        """Initialise the entity."""
        self.client: VideohubClient = entry.runtime_data
        self._entry = entry
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer=MANUFACTURER,
            model=self.client.state.model_name or "Videohub",
            name=entry.title,
        )

    @property
    def available(self) -> bool:
        """Return True when the hub is connected and a chassis is attached."""
        return self.client.connected and self.client.state.device_present

    async def async_added_to_hass(self) -> None:
        """Subscribe to pushed updates."""
        self.async_on_remove(
            self.client.add_listener(self.async_write_ha_state)
        )
