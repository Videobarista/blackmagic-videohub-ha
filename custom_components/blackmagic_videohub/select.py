"""Route selection for the Blackmagic Videohub integration.

One select entity per video output. The output is the entity; the dropdown
picks which input feeds it. That is the only direction this integration
works in, because it is how a router is operated: an input may feed many
outputs, but an output has exactly one source.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VideohubConfigEntry
from .const import (
    ATTR_INPUT,
    CONF_HIDE_DEFAULT_INPUTS,
    DEFAULT_HIDE_DEFAULT_INPUTS,
    SERVICE_REFRESH,
    SERVICE_ROUTE,
)
from .entity import VideohubEntity, port_number
from .videohub import (
    BLOCK_INPUT_LABELS,
    BLOCK_LOCKS,
    BLOCK_OUTPUT_LABELS,
    BLOCK_ROUTING,
    LOCK_LOCKED,
    LOCK_OWNED,
    LOCK_UNLOCKED,
    VideohubError,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one select per video output that physically exists."""
    client = entry.runtime_data
    async_add_entities(
        VideohubOutputSelect(entry, index) for index in client.state.usable_outputs()
    )

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_ROUTE,
        {vol.Required(ATTR_INPUT): cv.string},
        "async_route_source",
    )
    platform.async_register_entity_service(SERVICE_REFRESH, {}, "async_refresh_state")


class VideohubOutputSelect(VideohubEntity, SelectEntity):
    """A video output, with every usable video input as an option."""

    _attr_icon = "mdi:video-switch"

    def __init__(self, entry: VideohubConfigEntry, index: int) -> None:
        """Initialise the output."""
        super().__init__(entry)
        self._index = index
        self._attr_unique_id = f"{entry.entry_id}_output_{index}"
        self._hide_default_inputs = entry.options.get(
            CONF_HIDE_DEFAULT_INPUTS, DEFAULT_HIDE_DEFAULT_INPUTS
        )

    @property
    def name(self) -> str:
        """Follow the label set on the Videohub, prefixed to sort correctly."""
        number = port_number(self._index, self.client.state.video_outputs)
        return f"{number} {self.client.state.output_label(self._index)}"

    def _option(self, source: int) -> str:
        """Format an input as a unique, readable option."""
        number = port_number(source, self.client.state.video_inputs)
        return f"{number}: {self.client.state.input_label(source)}"

    @property
    def options(self) -> list[str]:
        """Return the inputs worth offering."""
        sources = self.client.state.usable_inputs(self._hide_default_inputs)
        current = self.client.state.routing.get(self._index)
        if current is not None and current not in sources:
            # Never hide what this output is actually watching; a filtered
            # dropdown that cannot show the current state is worse than a
            # long one.
            sources = sorted([*sources, current])
        return [self._option(source) for source in sources]

    @property
    def current_option(self) -> str | None:
        """Return the input currently routed to this output."""
        source = self.client.state.routing.get(self._index)
        if source is None or not 0 <= source < self.client.state.video_inputs:
            return None
        return self._option(source)

    @property
    def _lock(self) -> str:
        """Return the raw lock character for this output."""
        return self.client.state.locks.get(self._index, LOCK_UNLOCKED)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the raw numbers, for templates and dashboard cards."""
        source = self.client.state.routing.get(self._index)
        owner = {LOCK_OWNED: "home_assistant", LOCK_LOCKED: "other_client"}
        return {
            "output_number": self._index + 1,
            "output_label": self.client.state.output_label(self._index),
            "input_number": None if source is None else source + 1,
            "input_label": None if source is None else self.client.state.input_label(source),
            "locked": self._lock != LOCK_UNLOCKED,
            "locked_by": owner.get(self._lock),
            "port_type": self.client.state.output_status.get(self._index),
        }

    async def async_select_option(self, option: str) -> None:
        """Route the input picked in the dropdown."""
        number, separator, _ = option.partition(":")
        if not separator or not number.strip().isdigit():
            raise ServiceValidationError(f"Cannot read an input number from {option!r}")
        await self._async_route(int(number.strip()) - 1)

    async def async_route_source(self, **kwargs: str) -> None:
        """Handle the route action: accepts a port number or an exact label."""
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
                raise ServiceValidationError(f"No input is labelled {value!r}")
            if len(matches) > 1:
                numbers = ", ".join(str(index + 1) for index in matches)
                raise ServiceValidationError(
                    f"Input label {value!r} is not unique (ports {numbers}); "
                    "use the port number instead"
                )
            source = matches[0]

        if not 0 <= source < state.video_inputs:
            raise ServiceValidationError(f"Input {value} is out of range (1-{state.video_inputs})")
        await self._async_route(source)

    async def async_refresh_state(self) -> None:
        """Ask the Videohub to resend its labels, routing and locks."""
        try:
            for block in (
                BLOCK_INPUT_LABELS,
                BLOCK_OUTPUT_LABELS,
                BLOCK_ROUTING,
                BLOCK_LOCKS,
            ):
                await self.client.async_request_block(block)
        except VideohubError as err:
            raise HomeAssistantError(f"Refreshing the Videohub failed: {err}") from err

    async def _async_route(self, source: int) -> None:
        """Send the routing command, honouring the output's lock."""
        if self._lock != LOCK_UNLOCKED:
            raise HomeAssistantError(
                f"Output {self._index + 1} is locked; release the lock before routing"
            )
        if not self.client.state.input_fitted(source):
            raise ServiceValidationError(f"Input {source + 1} has no card fitted on this Videohub")
        try:
            await self.client.async_set_route(self._index, source)
        except VideohubError as err:
            raise HomeAssistantError(f"Routing on the Videohub failed: {err}") from err
