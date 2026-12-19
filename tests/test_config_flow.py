"""Tests for the Blackmagic Videohub config flow."""

from __future__ import annotations

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.blackmagic_videohub.const import (
    CONF_HIDE_DEFAULT_INPUTS,
    CONF_LOCK_SWITCHES,
    CONF_MONITOR_ONLY,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import HOST, PORT, FakeClient

PROBE = "custom_components.blackmagic_videohub.config_flow.VideohubClient"


async def test_user_flow(hass: HomeAssistant, mock_setup_entry) -> None:
    """A good address creates an entry named after the model."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(PROBE, return_value=FakeClient(HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Blackmagic Smart Videohub"
    assert result["data"] == {CONF_HOST: HOST, CONF_PORT: PORT}
    assert result["result"].unique_id == HOST


async def test_user_flow_cannot_connect(hass: HomeAssistant, mock_setup_entry) -> None:
    """An unreachable address shows an error and lets you retry."""
    client = FakeClient(HOST)
    client.fail = True

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE, return_value=client):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    with patch(PROBE, return_value=FakeClient(HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_no_device(hass: HomeAssistant, mock_setup_entry) -> None:
    """A server with no chassis attached is refused with its own message."""
    client = FakeClient(HOST)
    client.state.present = "false"
    client.state.video_outputs = 0

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE, return_value=client):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_device"}


async def test_user_flow_invalid_host(hass: HomeAssistant, mock_setup_entry) -> None:
    """A host that is not an address or hostname never reaches the network."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE) as probe:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "not a host!", CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    assert probe.call_count == 0


async def test_user_flow_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """The same Videohub cannot be added twice."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE, return_value=FakeClient(HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """The address of an existing Videohub can be changed."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch(PROBE, return_value=FakeClient(HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: 9991}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_PORT] == 9991


async def test_reconfigure_invalid_host(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Reconfiguring validates the host too."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "", CONF_PORT: PORT}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOST: "invalid_host"}


async def test_options_flow(hass: HomeAssistant, setup_integration) -> None:
    """The options are stored and the entry reloads."""
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MONITOR_ONLY: True,
            CONF_LOCK_SWITCHES: False,
            CONF_HIDE_DEFAULT_INPUTS: True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MONITOR_ONLY] is True
    assert entry.options[CONF_LOCK_SWITCHES] is False
    assert entry.options[CONF_HIDE_DEFAULT_INPUTS] is True


UID = "7C2E0D0000AA"
OTHER_UID = "7C2E0D0000BB"
NEW_HOST = "192.0.2.20"


def device(host: str, unique_id: str | None = UID, name: str | None = None) -> FakeClient:
    """A fake Videohub that reports a unique id, as protocol 2.8 firmware does."""
    client = FakeClient(host)
    client.state.unique_id = unique_id
    client.state.friendly_name = name
    return client


async def test_user_flow_keys_on_device_id(hass: HomeAssistant, mock_setup_entry) -> None:
    """Firmware with a unique id gets an entry keyed on it, named as the user named it."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE, return_value=device(HOST, name="Studio router")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Studio router"
    assert result["result"].unique_id == UID


async def test_user_flow_follows_a_moved_hub(hass: HomeAssistant, mock_setup_entry) -> None:
    """Adding a known hub at a new address updates it instead of duplicating it."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=UID, data={CONF_HOST: HOST, CONF_PORT: PORT})
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with patch(PROBE, return_value=device(NEW_HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_reconfigure_to_a_new_address(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """An address-keyed hub can move; its identity follows the new address."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(PROBE, return_value=device(NEW_HOST, unique_id=None)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_HOST] == NEW_HOST
    assert config_entry.unique_id == NEW_HOST


async def test_reconfigure_same_device_new_address(hass: HomeAssistant, mock_setup_entry) -> None:
    """A device-keyed hub at a new address keeps its identity."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=UID, data={CONF_HOST: HOST, CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    with patch(PROBE, return_value=device(NEW_HOST)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.unique_id == UID


async def test_reconfigure_refuses_a_different_device(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """Pointing an entry at another chassis is refused, not done silently."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=UID, data={CONF_HOST: HOST, CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    with patch(PROBE, return_value=device(NEW_HOST, unique_id=OTHER_UID)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wrong_device"}
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure_onto_another_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """A hub that already has its own entry cannot be taken over by another."""
    config_entry.add_to_hass(hass)
    MockConfigEntry(
        domain=DOMAIN, unique_id=OTHER_UID, data={CONF_HOST: NEW_HOST, CONF_PORT: PORT}
    ).add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(PROBE, return_value=device(NEW_HOST, unique_id=OTHER_UID)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_HOST] == HOST


async def test_reconfigure_cannot_connect(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """An unreachable new address shows an error and changes nothing."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    client = device(NEW_HOST)
    client.fail = True
    with patch(PROBE, return_value=client):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: NEW_HOST, CONF_PORT: PORT}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert config_entry.data[CONF_HOST] == HOST
