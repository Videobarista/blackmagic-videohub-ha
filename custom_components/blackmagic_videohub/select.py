"""Route selection for the Blackmagic Videohub integration.

One select entity per video output. The output is the entity; the dropdown
picks which input feeds it. That is the only direction this integration
works in, because it is how a router is operated: an input may feed many
outputs, but an output has exactly one source.
"""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VideohubConfigEntry
from .const import ATTR_INPUT, CONF_HIDE_DEFAULT_INPUTS, DEFAULT_HIDE_DEFAULT_INPUTS, DOMAIN
from .entity import VideohubEntity, port_number, raise_for_client_error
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

# Nothing is polled, and the client sends one command at a time itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one select per video output that physically exists."""
    client = entry.runtime_data
    async_add_entities(
        VideohubOutputSelect(entry, index) for index in client.state.usable_outputs()
    )


class VideohubOutputSelect(VideohubEntity, SelectEntity):
    """A video output, with every usable video input as an option."""

    _attr_translation_key = "output"

    def __init__(self, entry: VideohubConfigEntry, index: int) -> None:
        """Initialise the output."""
        super().__init__(entry)
        self._index = index
        self._attr_unique_id = f"{entry.entry_id}_output_{index}"
        # Named after the label set on the Videohub, prefixed with a padded
        # number so a 64-output rack sorts correctly ("01 PGM").
        self._attr_translation_placeholders = {
            "number": port_number(index, self.client.state.video_outputs),
            "label": self.client.state.output_label(index),
        }
        self._hide_default_inputs = entry.options.get(
            CONF_HIDE_DEFAULT_INPUTS, DEFAULT_HIDE_DEFAULT_INPUTS
        )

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
        """Return the input routed to this output, or None while unknown."""
        source = self.client.state.routing.get(self._index)
        if source is None or not 0 <= source < self.client.state.video_inputs:
            return None
        return self._option(source)

    @property
    def _lock(self) -> str | None:
        """Return the raw lock character, or None while the hub has not said."""
        return self.client.state.locks.get(self._index)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the raw numbers, for templates and dashboard cards."""
        source = self.client.state.routing.get(self._index)
        lock = self._lock
        owner = {LOCK_OWNED: "home_assistant", LOCK_LOCKED: "other_client"}
        return {
            "output_number": self._index + 1,
            "output_label": self.client.state.output_label(self._index),
            "input_number": None if source is None else source + 1,
            "input_label": None if source is None else self.client.state.input_label(source),
            # Unknown stays unknown: never report a lock state the hub did not send.
            "locked": None if lock is None else lock != LOCK_UNLOCKED,
            "locked_by": owner.get(lock) if lock is not None else None,
            "port_type": self.client.state.output_status.get(self._index),
        }

    async def async_select_option(self, option: str) -> None:
        """Route the input picked in the dropdown."""
        number, separator, _ = option.partition(":")
        if not separator or not number.strip().isdigit():
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": option},
            )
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
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_input_label",
                    translation_placeholders={"label": value},
                )
            if len(matches) > 1:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="ambiguous_input_label",
                    translation_placeholders={
                        "label": value,
                        "ports": ", ".join(str(index + 1) for index in matches),
                    },
                )
            source = matches[0]

        if not 0 <= source < state.video_inputs:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="input_out_of_range",
                translation_placeholders={"input": value, "count": str(state.video_inputs)},
            )
        await self._async_route(source)

    async def async_refresh_state(self) -> None:
        """Ask the Videohub to resend its labels, routing and locks."""
        try:
            for block in (BLOCK_INPUT_LABELS, BLOCK_OUTPUT_LABELS, BLOCK_ROUTING, BLOCK_LOCKS):
                await self.client.async_request_block(block)
        except VideohubError as err:
            raise_for_client_error(err)

    async def _async_route(self, source: int) -> None:
        """Send the routing command, honouring the output's lock."""
        self._raise_if_monitor_only()
        if self._lock in (LOCK_OWNED, LOCK_LOCKED):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="output_locked",
                translation_placeholders={"output": str(self._index + 1)},
            )
        if not self.client.state.input_fitted(source):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="input_not_fitted",
                translation_placeholders={"input": str(source + 1)},
            )
        try:
            await self.client.async_set_route(self._index, source)
        except VideohubError as err:
            raise_for_client_error(err)
