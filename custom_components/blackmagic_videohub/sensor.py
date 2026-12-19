"""Sensors for the Blackmagic Videohub integration."""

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

# Home Assistant refuses a state longer than this.
MAX_STATE_LENGTH = 255


@dataclass(frozen=True, kw_only=True)
class VideohubSensorDescription(SensorEntityDescription):
    """Describes a Videohub sensor."""

    value_fn: Callable[[VideohubClient], str | int | None]
    needs_device: bool = True


DIAGNOSTIC_SENSORS: tuple[VideohubSensorDescription, ...] = (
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
        key="device_message",
        name="Device message",
        icon="mdi:message-alert-outline",
        value_fn=lambda client: (client.device_message or "none")[:MAX_STATE_LENGTH],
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


class VideohubRoutingSensor(VideohubEntity, SensorEntity):
    """The whole crosspoint map in one entity.

    The state is how many different inputs are on air; the attributes hold the
    full output-to-input map, which is what a dashboard card or a template
    wants rather than reading dozens of select entities.
    """

    _attr_icon = "mdi:matrix"
    _attr_name = "Routing"

    def __init__(self, entry: VideohubConfigEntry) -> None:
        """Initialise the sensor."""
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_routing"

    @property
    def native_value(self) -> int | None:
        """Return how many distinct inputs are routed somewhere."""
        if not self.available:
            return None
        outputs = self.client.state.usable_outputs()
        sources = {
            self.client.state.routing[index]
            for index in outputs
            if index in self.client.state.routing
        }
        return len(sources)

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
                index + 1 for index in state.usable_outputs() if state.locks.get(index, "U") != "U"
            ],
        }
