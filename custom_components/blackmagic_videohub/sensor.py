"""Diagnostic sensors for the Blackmagic Videohub integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VideohubConfigEntry
from .entity import VideohubEntity
from .videohub import VideohubClient


@dataclass(frozen=True, kw_only=True)
class VideohubSensorDescription(SensorEntityDescription):
    """Describes a Videohub diagnostic sensor."""

    value_fn: Callable[[VideohubClient], str | int | None]
    needs_device: bool = True


SENSORS: tuple[VideohubSensorDescription, ...] = (
    VideohubSensorDescription(
        key="ip_address",
        name="IP address",
        icon="mdi:ip-network",
        value_fn=lambda client: client.host,
        needs_device=False,
    ),
    VideohubSensorDescription(
        key="device_status",
        name="Device status",
        icon="mdi:information-outline",
        value_fn=lambda client: client.state.present if client.connected else None,
        needs_device=False,
    ),
    VideohubSensorDescription(
        key="model_name",
        name="Model",
        icon="mdi:router-network",
        value_fn=lambda client: client.state.model_name,
    ),
    VideohubSensorDescription(
        key="protocol_version",
        name="Protocol version",
        icon="mdi:protocol",
        value_fn=lambda client: client.state.protocol_version,
    ),
    VideohubSensorDescription(
        key="video_inputs",
        name="Video inputs",
        icon="mdi:import",
        value_fn=lambda client: client.state.video_inputs,
    ),
    VideohubSensorDescription(
        key="video_outputs",
        name="Video outputs",
        icon="mdi:export",
        value_fn=lambda client: client.state.video_outputs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the diagnostic sensors."""
    async_add_entities(
        VideohubSensor(entry, description) for description in SENSORS
    )


class VideohubSensor(VideohubEntity, SensorEntity):
    """A read-only piece of hub information."""

    entity_description: VideohubSensorDescription
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, entry: VideohubConfigEntry, description: VideohubSensorDescription
    ) -> None:
        """Initialise the sensor."""
        super().__init__(entry)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def available(self) -> bool:
        """Host details stay available even while disconnected."""
        if not self.entity_description.needs_device:
            return True
        return super().available

    @property
    def native_value(self) -> str | int | None:
        """Return the current value."""
        return self.entity_description.value_fn(self.client)
