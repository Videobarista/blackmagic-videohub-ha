"""Tests for setting up and unloading the Blackmagic Videohub integration."""

from __future__ import annotations

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.blackmagic_videohub.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .conftest import FakeClient


async def test_setup_and_unload(hass: HomeAssistant, setup_integration) -> None:
    """A reachable Videohub sets up, then unloads cleanly."""
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_retries_without_a_cached_layout(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> None:
    """A Videohub that has never been seen cannot be set up while offline."""
    fake_client.fail = True
    config_entry.add_to_hass(hass)
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_offline_setup_from_cached_layout(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> None:
    """Once the layout is known, an offline Videohub sets up as unavailable."""
    config_entry.add_to_hass(hass)

    # First, a normal setup so the layout is cached.
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    # Now the hub is switched off: entities must exist and be unavailable,
    # rather than the entry failing to set up.
    offline = FakeClient(fake_client.host)
    offline.fail = True
    offline.state.video_inputs = 0
    offline.state.video_outputs = 0
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=offline):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert offline.state.video_outputs == 4  # restored from the cache

    state = hass.states.get("select.blackmagic_smart_videohub_01_out_1")
    assert state is not None
    assert state.state == "unavailable"

    connection = hass.states.get("binary_sensor.blackmagic_smart_videohub_connection")
    assert connection is not None
    assert connection.state == "off"


async def test_layout_change_reloads(hass: HomeAssistant, setup_integration) -> None:
    """A different chassis on the same server rebuilds the entities."""
    client = setup_integration
    assert hass.states.get("select.blackmagic_smart_videohub_04_out_4") is not None

    client.state.video_outputs = 2
    client.state.output_labels = {0: "OUT 1", 1: "OUT 2"}
    client.state.routing = {0: 0, 1: 1}
    client.state.locks = {0: "U", 1: "U"}
    client.notify()
    await hass.async_block_till_done()

    # Home Assistant keeps an entity that disappears in the registry, marked
    # unavailable, rather than deleting it outright.
    gone = hass.states.get("select.blackmagic_smart_videohub_04_out_4")
    assert gone is not None
    assert gone.state == "unavailable"
    assert hass.states.get("select.blackmagic_smart_videohub_02_out_2").state == "02: CAM 2"


async def test_diagnostics(hass: HomeAssistant, setup_integration) -> None:
    """Diagnostics describe the hub without leaking its address."""
    from custom_components.blackmagic_videohub.diagnostics import (
        async_get_config_entry_diagnostics,
    )
    from homeassistant.components.diagnostics import REDACTED

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["connected"] is True
    assert data["state"]["video_outputs"] == 4
    assert data["entry"]["data"]["host"] == REDACTED
    assert data["entry"]["unique_id"] == REDACTED


async def test_entry_adopts_the_device_unique_id(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> None:
    """An entry made before 0.3.0 (keyed on the address) moves to the device id."""
    fake_client.state.unique_id = "7C2E0D0000AA"
    config_entry.add_to_hass(hass)
    assert config_entry.unique_id == fake_client.host
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert config_entry.unique_id == "7C2E0D0000AA"


async def test_entry_keeps_its_id_when_another_owns_the_device(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> None:
    """The device id is not taken from an entry that already holds it."""
    fake_client.state.unique_id = "7C2E0D0000AA"
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="7C2E0D0000AA",
        data={"host": "192.0.2.99", "port": 9990},
    ).add_to_hass(hass)
    config_entry.add_to_hass(hass)
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client):
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert config_entry.unique_id == fake_client.host


async def test_diagnostics_redact_the_device_id(hass: HomeAssistant, setup_integration) -> None:
    """The unique id (a MAC address) never appears in diagnostics."""
    from custom_components.blackmagic_videohub.diagnostics import (
        async_get_config_entry_diagnostics,
    )
    from homeassistant.components.diagnostics import REDACTED

    setup_integration.state.unique_id = "7C2E0D0000AA"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["state"]["unique_id"] == REDACTED
    assert "7C2E0D0000AA" not in str(data)
