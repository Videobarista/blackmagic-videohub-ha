"""Output locks for the Blackmagic Videohub integration."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VideohubConfigEntry
from .const import (
    CONF_LOCK_SWITCHES,
    CONF_MONITOR_ONLY,
    DEFAULT_LOCK_SWITCHES,
    DEFAULT_MONITOR_ONLY,
    DOMAIN,
)
from .entity import VideohubEntity, port_number, raise_for_client_error
from .videohub import LOCK_FORCE, LOCK_LOCKED, LOCK_OWNED, LOCK_UNLOCKED, VideohubError

# Nothing is polled, and the client sends one command at a time itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VideohubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one lock switch per video output, unless they are turned off."""
    if entry.options.get(CONF_MONITOR_ONLY, DEFAULT_MONITOR_ONLY):
        return
    if not entry.options.get(CONF_LOCK_SWITCHES, DEFAULT_LOCK_SWITCHES):
        return

    client = entry.runtime_data
    async_add_entities(VideohubOutputLock(entry, index) for index in client.state.usable_outputs())


class VideohubOutputLock(VideohubEntity, SwitchEntity):
    """Lock state of a video output. Off means unlocked.

    The integration never locks an output by itself: it starts unlocked and
    stays that way until somebody turns this on. A locked output refuses route
    changes until the lock is released.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "output_lock"

    def __init__(self, entry: VideohubConfigEntry, index: int) -> None:
        """Initialise the lock."""
        super().__init__(entry)
        self._index = index
        self._attr_unique_id = f"{entry.entry_id}_output_{index}_lock"
        self._attr_translation_placeholders = {
            "number": port_number(index, self.client.state.video_outputs),
            "label": self.client.state.output_label(index),
        }

    @property
    def _lock(self) -> str | None:
        """Return the raw lock character, or None while the hub has not said."""
        return self.client.state.locks.get(self._index)

    @property
    def available(self) -> bool:
        """Unavailable while the lock state is unknown, so it cannot be toggled blind."""
        return super().available and self._lock is not None

    @property
    def is_on(self) -> bool | None:
        """Return True when the output is locked, by anyone."""
        lock = self._lock
        return None if lock is None else lock != LOCK_UNLOCKED

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose which client owns the lock."""
        owner = {LOCK_OWNED: "home_assistant", LOCK_LOCKED: "other_client"}
        return {
            "output_number": self._index + 1,
            "output_label": self.client.state.output_label(self._index),
            "locked_by": owner.get(self._lock) if self._lock is not None else None,
        }

    async def async_turn_on(self, **kwargs: object) -> None:
        """Lock the output for Home Assistant."""
        await self._async_set(LOCK_OWNED)

    async def async_turn_off(self, **kwargs: object) -> None:
        """Release a lock Home Assistant holds itself."""
        if self._lock == LOCK_LOCKED:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="locked_by_other",
                translation_placeholders={"output": str(self._index + 1)},
            )
        await self._async_set(LOCK_UNLOCKED)

    async def async_force_unlock(self) -> None:
        """Override a lock held by another client."""
        await self._async_set(LOCK_FORCE)

    async def _async_set(self, lock: str) -> None:
        """Send the lock command."""
        self._raise_if_monitor_only()
        try:
            await self.client.async_set_lock(self._index, lock)
        except VideohubError as err:
            raise_for_client_error(err)
