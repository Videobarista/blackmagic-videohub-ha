"""Sensors for the Blackmagic Videohub integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VideohubConfigEntry
from .entity import VideohubEntity
from .videohub import (
    DEVICE_MESSAGES,
    LOCK_LOCKED,
    LOCK_OWNED,
    PRESENT_FALSE,
    PRESENT_NEEDS_UPDATE,
    PRESENT_TRUE,
    VideohubClient,
)

# Nothing is polled; every value is pushed by the client.
PARALLEL_UPDATES = 0

# What "Device present" means, as translatable states.
DEVICE_STATUS = {
    PRESENT_TRUE: "ready",
    PRESENT_FALSE: "no_chassis",
    PRESENT_NEEDS_UPDATE: "needs_update",
}

NO_MESSAGE = "none"


def _device_status(client: VideohubClient) -> str | None:
    """Return the chassis status, or None while it is not known."""
    if not client.connected:
        return None
    return DEVICE_STATUS.get(client.state.present or "")


@dataclass(frozen=True, kw_only=True)
class VideohubSensorDescription(SensorEntityDescription):
    """Describes a Videohub sensor."""

    value_fn: Callable[[VideohubClient], str | int | None]
    needs_device: bool = True


DIAGNOSTIC_SENSORS: tuple[VideohubSensorDescription, ...] = (
    VideohubSensorDescription(
        key="ip_address",
        translation_key="ip_address",
        value_fn=lambda client: client.host,
        needs_device=False,
    ),
    VideohubSensorDescription(
        key="device_status",
        translation_key="device_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(DEVICE_STATUS.values()),
        value_fn=_device_status,
        needs_device=False,
    ),
    VideohubSensorDescription(
        key="device_message",
        translation_key="device_message",
        device_class=SensorDeviceClass.ENUM,
        options=[NO_MESSAGE, *DEVICE_MESSAGES],
        value_fn=lambda client: client.device_message or NO_MESSAGE,
        needs_device=False,
    ),
    # Fixed facts about the chassis, also shown on the device page: off by
    # default so they do not crowd a large router's entity list.
    VideohubSensorDescription(
        key="model_name",
        translation_key="model_name",
        value_fn=lambda client: client.state.model_name,
        entity_registry_enabled_default=False,
    ),
    VideohubSensorDescription(
        key="protocol_version",
        translation_key="protocol_version",
        value_fn=lambda client: client.state.protocol_version,
        entity_registry_enabled_default=False,
    ),
    VideohubSensorDescription(
        key="video_inputs",
        translation_key="video_inputs",
        value_fn=lambda client: client.state.video_inputs,
        entity_registry_enabled_default=False,
    ),
    VideohubSensorDescription(
        key="video_outputs",
        translation_key="video_outputs",
        value_fn=lambda client: client.state.video_outputs,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    entities: list[VideohubEntity] = [
        VideohubSensor(entry, description) for description in DIAGNOSTIC_SENSORS
    ]
    entities.append(VideohubRoutingSensor(entry))
    async_add_entities(entities)


class VideohubSensor(VideohubEntity, SensorEntity):
    """A read-only piece of information about the hub."""

    entity_description: VideohubSensorDescription
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: VideohubConfigEntry, description: VideohubSensorDescription) -> None:
        """Initialise the sensor."""
        super().__init__(entry)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def available(self) -> bool:
        """Host-level details stay available even while disconnected."""
        if not self.entity_description.needs_device:
            return True
        return super().available

    @property
    def native_value(self) -> str | int | None:
        """Return the current value."""
        return self.entity_description.value_fn(self.client)

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Say which request the hub rejected, for the device message."""
        if self.entity_description.key != "device_message":
            return None
        return {"rejected_block": self.client.rejected_block}


class VideohubRoutingSensor(VideohubEntity, SensorEntity):
    """The whole crosspoint map in one entity.

    The state is how many different inputs are on air; the attributes hold the
    full output-to-input map, which is what a dashboard card or a template
    wants rather than reading dozens of select entities.
    """

    _attr_translation_key = "routing"

    def __init__(self, entry: VideohubConfigEntry) -> None:
        """Initialise the sensor."""
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_routing"

    @property
    def native_value(self) -> int | None:
        """Return how many distinct inputs are routed somewhere."""
        state = self.client.state
        return len(
            {state.routing[index] for index in state.usable_outputs() if index in state.routing}
        )

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the full crosspoint map."""
        state = self.client.state
        routes: dict[str, object] = {}
        by_number: dict[str, int] = {}
        for index in state.usable_outputs():
            source = state.routing.get(index)
            if source is None:
                continue
            routes[state.output_label(index)] = state.input_label(source)
            by_number[str(index + 1)] = source + 1
        return {
            "routes": routes,
            "routes_by_number": by_number,
            "input_labels": {str(i + 1): state.input_label(i) for i in range(state.video_inputs)},
            "output_labels": {
                str(i + 1): state.output_label(i) for i in range(state.video_outputs)
            },
            "take_mode": state.take_mode,
            "locked_outputs": [
                index + 1
                for index in state.usable_outputs()
                if state.locks.get(index) in (LOCK_OWNED, LOCK_LOCKED)
            ],
        }
