"""Base entity for the Blackmagic Videohub integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import VideohubConfigEntry
from .const import DOMAIN, MANUFACTURER
from .videohub import VideohubClient


def port_number(index: int, total: int) -> str:
    """Return a 1-based, zero-padded port number, so names sort correctly."""
    width = max(2, len(str(max(total, 1))))
    return str(index + 1).zfill(width)


class VideohubEntity(Entity):
    """Common plumbing: device info, availability and pushed updates."""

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
            configuration_url=None,
        )

    @property
    def available(self) -> bool:
        """Return True while the server is connected and a chassis is attached."""
        return self.client.connected and self.client.state.device_present

    async def async_added_to_hass(self) -> None:
        """Subscribe to pushed updates."""
        self.async_on_remove(self.client.add_listener(self.async_write_ha_state))
