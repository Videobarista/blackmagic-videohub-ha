"""Connectivity sensor for the Blackmagic Videohub integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VideohubConfigEntry
from .entity import VideohubEntity

# Nothing is polled; the state is pushed by the client.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the connectivity sensor."""
    async_add_entities([VideohubConnection(entry)])


class VideohubConnection(VideohubEntity, BinarySensorEntity):
    """Whether the connection to the Videohub Server is up."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "connection"

    def __init__(self, entry: VideohubConfigEntry) -> None:
        """Initialise the sensor."""
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_connection"

    @property
    def available(self) -> bool:
        """Always available; reporting the outage is this entity's job."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True while connected."""
        return self.client.connected
