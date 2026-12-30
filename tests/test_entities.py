"""Tests for the entities of the Blackmagic Videohub integration."""

from __future__ import annotations

import pytest

from custom_components.blackmagic_videohub.const import (
    CONF_MONITOR_ONLY,
    DOMAIN,
    SERVICE_FORCE_UNLOCK,
    SERVICE_REFRESH,
    SERVICE_ROUTE,
)
from homeassistant.components.select import (
    ATTR_OPTION,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

OUT1 = "select.blackmagic_smart_videohub_01_out_1"
LOCK1 = "switch.blackmagic_smart_videohub_01_out_1_lock"


async def test_output_select(hass: HomeAssistant, setup_integration) -> None:
    """Each output is a select whose options are the inputs."""
    state = hass.states.get(OUT1)
    assert state is not None
    assert state.state == "01: CAM 1"
    assert state.attributes["options"] == [
        "01: CAM 1",
        "02: CAM 2",
        "03: CAM 3",
        "04: CAM 4",
    ]
    assert state.attributes["output_number"] == 1
    assert state.attributes["input_number"] == 1
    assert state.attributes["locked"] is False


async def test_select_option_routes(hass: HomeAssistant, setup_integration) -> None:
    """Picking an option routes that input to this output."""
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "03: CAM 3"},
        blocking=True,
    )
    assert setup_integration.routes == [(0, 2)]
    assert hass.states.get(OUT1).state == "03: CAM 3"


async def test_route_action_by_number_and_label(hass: HomeAssistant, setup_integration) -> None:
    """The route action takes a port number or an exact label."""
    await hass.services.async_call(
        DOMAIN, SERVICE_ROUTE, {ATTR_ENTITY_ID: OUT1, "input": "2"}, blocking=True
    )
    assert setup_integration.routes[-1] == (0, 1)

    await hass.services.async_call(
        DOMAIN, SERVICE_ROUTE, {ATTR_ENTITY_ID: OUT1, "input": "CAM 4"}, blocking=True
    )
    assert setup_integration.routes[-1] == (0, 3)


async def test_route_action_rejects_unknown_label(hass: HomeAssistant, setup_integration) -> None:
    """An unknown label is refused before anything is sent."""
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ROUTE,
            {ATTR_ENTITY_ID: OUT1, "input": "NO SUCH INPUT"},
            blocking=True,
        )
    assert setup_integration.routes == []


async def test_route_action_rejects_duplicate_label(hass: HomeAssistant, setup_integration) -> None:
    """A label shared by two inputs must be refused, not guessed at."""
    setup_integration.state.input_labels[1] = "CAM 1"
    with pytest.raises(ServiceValidationError, match="not unique"):
        await hass.services.async_call(
            DOMAIN, SERVICE_ROUTE, {ATTR_ENTITY_ID: OUT1, "input": "CAM 1"}, blocking=True
        )
    assert setup_integration.routes == []


async def test_route_action_rejects_out_of_range(hass: HomeAssistant, setup_integration) -> None:
    """A port number beyond the chassis is refused."""
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, SERVICE_ROUTE, {ATTR_ENTITY_ID: OUT1, "input": "99"}, blocking=True
        )
    assert setup_integration.routes == []


async def test_lock_blocks_routing(hass: HomeAssistant, setup_integration) -> None:
    """A locked output refuses a route change until it is unlocked."""
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: LOCK1}, blocking=True
    )
    assert setup_integration.set_locks == [(0, "O")]
    assert hass.states.get(LOCK1).state == "on"

    with pytest.raises(HomeAssistantError, match="locked"):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "02: CAM 2"},
            blocking=True,
        )
    assert setup_integration.routes == []

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: LOCK1}, blocking=True
    )
    assert setup_integration.set_locks[-1] == (0, "U")

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "02: CAM 2"},
        blocking=True,
    )
    assert setup_integration.routes == [(0, 1)]


async def test_foreign_lock_needs_force(hass: HomeAssistant, setup_integration) -> None:
    """A lock held elsewhere cannot simply be switched off."""
    setup_integration.state.locks[0] = "L"
    setup_integration.notify()
    await hass.async_block_till_done()
    assert hass.states.get(LOCK1).attributes["locked_by"] == "other_client"

    with pytest.raises(HomeAssistantError, match="another client"):
        await hass.services.async_call(
            SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: LOCK1}, blocking=True
        )

    await hass.services.async_call(
        DOMAIN, SERVICE_FORCE_UNLOCK, {ATTR_ENTITY_ID: LOCK1}, blocking=True
    )
    assert setup_integration.set_locks[-1] == (0, "F")


async def test_refresh_action(hass: HomeAssistant, setup_integration) -> None:
    """The refresh action asks the hub to resend its state."""
    await hass.services.async_call(DOMAIN, SERVICE_REFRESH, {ATTR_ENTITY_ID: OUT1}, blocking=True)
    assert "VIDEO OUTPUT ROUTING" in setup_integration.requested
    assert "VIDEO OUTPUT LOCKS" in setup_integration.requested


async def test_pushed_update_is_reflected(hass: HomeAssistant, setup_integration) -> None:
    """A route changed by other software shows up without polling."""
    setup_integration.state.routing[0] = 3
    setup_integration.notify()
    await hass.async_block_till_done()
    assert hass.states.get(OUT1).state == "04: CAM 4"


async def test_routing_sensor(hass: HomeAssistant, setup_integration) -> None:
    """The routing sensor carries the whole crosspoint map."""
    state = hass.states.get("sensor.blackmagic_smart_videohub_routing")
    assert state is not None
    assert state.state == "4"
    assert state.attributes["routes"]["OUT 1"] == "CAM 1"
    assert state.attributes["routes_by_number"]["1"] == 1


async def test_diagnostic_sensors(hass: HomeAssistant, setup_integration) -> None:
    """The host-level sensors are there and stay available."""
    assert (
        hass.states.get("sensor.blackmagic_smart_videohub_ip_address").state
        == setup_integration.host
    )
    # Port counts are disabled by default (they are on the device page too).
    assert hass.states.get("sensor.blackmagic_smart_videohub_video_outputs") is None
    assert hass.states.get("sensor.blackmagic_smart_videohub_device_message").state == "none"


async def test_monitor_only_creates_no_locks(hass: HomeAssistant, fake_client) -> None:
    """Monitor only means no lock switches and no control."""
    from unittest.mock import patch

    from pytest_homeassistant.common import MockConfigEntry

    from homeassistant.const import CONF_HOST, CONF_PORT

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Blackmagic Smart Videohub",
        unique_id=fake_client.host,
        data={CONF_HOST: fake_client.host, CONF_PORT: fake_client.port},
        options={CONF_MONITOR_ONLY: True},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert hass.states.get(OUT1) is not None
    assert hass.states.get(LOCK1) is None
