"""Route selection for the Blackmagic Videohub integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VideohubConfigEntry
from .const import ATTR_INPUT, SERVICE_ROUTE
from .entity import VideohubEntity
from .videohub import LOCK_UNLOCKED, VideohubError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one select per video output."""
    client = entry.runtime_data
    async_add_entities(
        VideohubOutputSelect(entry, index)
        for index in range(client.state.video_outputs)
    )

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_ROUTE,
        {vol.Required(ATTR_INPUT): cv.string},
        "async_route_source",
    )


class VideohubOutputSelect(VideohubEntity, SelectEntity):
    """A video output, with every video input as an option."""

    _attr_icon = "mdi:video-switch"

    def __init__(self, entry: VideohubConfigEntry, index: int) -> None:
        """Initialise the output."""
        super().__init__(entry)
        self._index = index
        self._attr_unique_id = f"{entry.entry_id}_output_{index}"

    @property
    def name(self) -> str:
        """Follow the label configured on the Videohub."""
        return self.client.state.output_label(self._index)

    def _option(self, source: int) -> str:
        """Format an input as a unique, readable option."""
        return f"{source + 1}: {self.client.state.input_label(source)}"

    @property
    def options(self) -> list[str]:
        """Return every video input."""
        return [
            self._option(source)
            for source in range(self.client.state.video_inputs)
        ]

    @property
    def current_option(self) -> str | None:
        """Return the currently routed input."""
        source = self.client.state.routing.get(self._index)
        if source is None:
            return None
        return self._option(source)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the raw numbers for templates and automations."""
        source = self.client.state.routing.get(self._index)
        return {
            "output_number": self._index + 1,
            "input_number": None if source is None else source + 1,
            "locked": self.client.state.locks.get(self._index, LOCK_UNLOCKED)
            != LOCK_UNLOCKED,
        }

    async def async_select_option(self, option: str) -> None:
        """Route the input picked in the dropdown."""
        number, _, _ = option.partition(":")
        await self._async_route(int(number) - 1)

    async def async_route_source(self, **kwargs: str) -> None:
        """Handle the route service: accepts a port number or a label."""
        value = str(kwargs[ATTR_INPUT]).strip()
        state = self.client.state

        if value.isdigit():
            source = int(value) - 1
        else:
            matches = [
                index
                for index in range(state.video_inputs)
                if state.input_label(index).casefold() == value.casefold()
            ]
            if not matches:
                raise ServiceValidationError(f"No input labelled '{value}'")
            if len(matches) > 1:
                raise ServiceValidationError(
                    f"Input label '{value}' is not unique, use the port number"
                )
            source = matches[0]

        if not 0 <= source < state.video_inputs:
            raise ServiceValidationError(
                f"Input {value} out of range (1-{state.video_inputs})"
            )
        await self._async_route(source)

    async def _async_route(self, source: int) -> None:
        """Send the routing command, honouring the lock."""
        if self.client.state.locks.get(self._index, LOCK_UNLOCKED) != LOCK_UNLOCKED:
            raise HomeAssistantError(
                f"Output {self._index + 1} is locked; unlock it before routing"
            )
        try:
            await self.client.async_set_route(self._index, source)
        except VideohubError as err:
            raise HomeAssistantError(f"Videohub route failed: {err}") from err
