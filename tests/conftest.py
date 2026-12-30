"""Fixtures for the Blackmagic Videohub tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.blackmagic_videohub.const import DOMAIN
from custom_components.blackmagic_videohub.videohub import VideohubState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

HOST = "192.0.2.10"
PORT = 9990


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading this custom integration in every test."""
    return


def build_state(inputs: int = 4, outputs: int = 4, present: str = "true") -> VideohubState:
    """Return a state mirror as a small Videohub would report it."""
    state = VideohubState()
    state.protocol_version = "2.3"
    state.present = present
    if present != "true":
        return state
    state.model_name = "Blackmagic Smart Videohub"
    state.video_inputs = inputs
    state.video_outputs = outputs
    state.input_labels = {i: f"CAM {i + 1}" for i in range(inputs)}
    state.output_labels = {i: f"OUT {i + 1}" for i in range(outputs)}
    state.routing = {i: i % inputs for i in range(outputs)}
    state.locks = {i: "U" for i in range(outputs)}
    return state


class FakeClient:
    """A stand-in for VideohubClient that never opens a socket."""

    def __init__(self, host: str, port: int = PORT, monitor_only: bool = False) -> None:
        """Initialise the fake."""
        self.host = host
        self.port = port
        self.monitor_only = monitor_only
        self.state = build_state()
        self.connected = False
        self.device_message: str | None = None
        self.rejected_block: str | None = None
        self.fail = False
        # Raised by the next command, to test how errors reach the user.
        self.command_error: Exception | None = None
        self.routes: list[tuple[int, int]] = []
        self.set_locks: list[tuple[int, str]] = []
        self.requested: list[str] = []
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, callback):
        """Register a listener."""
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    def notify(self) -> None:
        """Fire the listeners, as a pushed update would."""
        for callback in list(self._listeners):
            callback()

    async def async_start(self) -> None:
        """Pretend to connect."""
        from custom_components.blackmagic_videohub.videohub import VideohubConnectionError

        if self.fail:
            raise VideohubConnectionError("unreachable")
        self.connected = True

    async def async_start_offline(self) -> None:
        """Pretend to start the reconnect loop."""
        self.connected = False

    async def async_stop(self) -> None:
        """Pretend to disconnect."""
        self.connected = False

    def _raise_command_error(self) -> None:
        """Raise the error a test asked for, once."""
        if self.command_error is not None:
            error, self.command_error = self.command_error, None
            raise error

    async def async_set_route(self, output: int, source: int) -> None:
        """Record a route and apply it, as the device echo would."""
        self._raise_command_error()
        self.routes.append((output, source))
        self.state.routing[output] = source
        self.notify()

    async def async_set_lock(self, output: int, lock: str) -> None:
        """Record a lock change and apply it."""
        self._raise_command_error()
        self.set_locks.append((output, lock))
        self.state.locks[output] = "U" if lock in ("U", "F") else lock
        self.notify()

    async def async_request_block(self, block: str) -> None:
        """Record a refresh request."""
        self._raise_command_error()
        self.requested.append(block)

    async def async_ping(self) -> None:
        """Do nothing."""


@pytest.fixture
def fake_client() -> FakeClient:
    """Return the fake client used by the integration under test."""
    return FakeClient(HOST, PORT)


@pytest.fixture
def mock_setup_entry():
    """Stop a created entry from being set up for real during a config flow.

    Without this, finishing the flow runs async_setup_entry, which builds a
    real client and opens a socket the test harness blocks.
    """
    with patch(
        "custom_components.blackmagic_videohub.async_setup_entry", return_value=True
    ) as mock:
        yield mock


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a config entry for a Videohub."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Blackmagic Smart Videohub",
        unique_id=HOST,
        data={CONF_HOST: HOST, CONF_PORT: PORT},
    )


@pytest.fixture
async def setup_integration(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> AsyncIterator[FakeClient]:
    """Set the integration up with the fake client in place."""
    config_entry.add_to_hass(hass)
    # The patch stays open for the whole test, so a reload (options change, or
    # the chassis layout changing) also gets the fake and never opens a socket.
    with patch(
        "custom_components.blackmagic_videohub.VideohubClient",
        return_value=fake_client,
    ):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        yield fake_client
