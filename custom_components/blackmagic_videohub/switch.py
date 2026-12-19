"""Output locks for the Blackmagic Videohub integration."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VideohubConfigEntry
from .const import (
    CONF_LOCK_SWITCHES,
    CONF_MONITOR_ONLY,
    DEFAULT_LOCK_SWITCHES,
    DEFAULT_MONITOR_ONLY,
    SERVICE_FORCE_UNLOCK,
)
from .entity import VideohubEntity, port_number
from .videohub import (
    LOCK_FORCE,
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
    """Set up one lock switch per video output, unless they are turned off."""
    if entry.options.get(CONF_MONITOR_ONLY, DEFAULT_MONITOR_ONLY):
        return
    if not entry.options.get(CONF_LOCK_SWITCHES, DEFAULT_LOCK_SWITCHES):
        return

    client = entry.runtime_data
    async_add_entities(VideohubOutputLock(entry, index) for index in client.state.usable_outputs())

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(SERVICE_FORCE_UNLOCK, {}, "async_force_unlock")


class VideohubOutputLock(VideohubEntity, SwitchEntity):
    """Lock state of a video output. Off means unlocked.

    The integration never locks an output by itself: it starts unlocked and
    stays that way until somebody turns this on. A locked output refuses route
    changes until the lock is released.
    """

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: VideohubConfigEntry, index: int) -> None:
        """Initialise the lock."""
        super().__init__(entry)
        self._index = index
        self._attr_unique_id = f"{entry.entry_id}_output_{index}_lock"

    @property
    def name(self) -> str:
        """Follow the output label, prefixed to sort correctly."""
        number = port_number(self._index, self.client.state.video_outputs)
        return f"{number} {self.client.state.output_label(self._index)} lock"

    @property
    def _lock(self) -> str:
        """Return the raw lock character."""
        return self.client.state.locks.get(self._index, LOCK_UNLOCKED)

    @property
    def is_on(self) -> bool:
        """Return True when the output is locked, by anyone."""
        return self._lock != LOCK_UNLOCKED

    @property
    def icon(self) -> str:
        """Show at a glance who holds the lock."""
        if self._lock == LOCK_LOCKED:
            return "mdi:lock-alert"
        return "mdi:lock" if self.is_on else "mdi:lock-open-variant"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose which client owns the lock."""
        owner = {LOCK_OWNED: "home_assistant", LOCK_LOCKED: "other_client"}
        return {
            "output_number": self._index + 1,
            "output_label": self.client.state.output_label(self._index),
            "locked_by": owner.get(self._lock),
        }

    async def async_turn_on(self, **kwargs: object) -> None:
        """Lock the output for Home Assistant."""
        await self._async_set(LOCK_OWNED)

    async def async_turn_off(self, **kwargs: object) -> None:
        """Release a lock Home Assistant holds itself."""
        if self._lock == LOCK_LOCKED:
            raise HomeAssistantError(
                f"Output {self._index + 1} is locked by another client; use the "
                f"{SERVICE_FORCE_UNLOCK} action to override it"
            )
        await self._async_set(LOCK_UNLOCKED)

    async def async_force_unlock(self) -> None:
        """Override a lock held by another client."""
        await self._async_set(LOCK_FORCE)

    async def _async_set(self, lock: str) -> None:
        """Send the lock command."""
        try:
            await self.client.async_set_lock(self._index, lock)
        except VideohubError as err:
            raise HomeAssistantError(f"Changing the lock failed: {err}") from err
