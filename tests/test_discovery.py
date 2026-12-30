"""Tests for zeroconf discovery of Videohubs."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import patch

from pytest_homeassistant.common import MockConfigEntry

from custom_components.blackmagic_videohub.const import DOMAIN
from homeassistant.config_entries import SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import HOST, PORT, FakeClient

PROBE = "custom_components.blackmagic_videohub.config_flow.VideohubClient"
UID = "7C2E0D0000AA"
NEW_HOST = "192.0.2.20"


def blackmagic_announcement(
    host: str = HOST, unique_id: str | None = "7c:2e:0d:00:00:aa", name: str = "Studio router"
) -> ZeroconfServiceInfo:
    """A _blackmagic._tcp announcement with class Videohub."""
    properties = {"class": "Videohub", "name": name, "txtvers": "1"}
    if unique_id is not None:
        properties["unique id"] = unique_id
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        port=9990,
        hostname="Videohub-7C2E0D0000AA.local.",
        type="_blackmagic._tcp.local.",
        name="Studio router._blackmagic._tcp.local.",
        properties=properties,
    )


def videohub_announcement(host: str = HOST, name: str = "Router") -> ZeroconfServiceInfo:
    """A _videohub._tcp announcement, which carries no TXT properties."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        port=9990,
        hostname="device.local.",
        type="_videohub._tcp.local.",
        name=f"{name}._videohub._tcp.local.",
        properties={},
    )


def device(
    host: str = HOST,
    unique_id: str | None = UID,
    model: str = "Blackmagic Smart Videohub 12G 40x40",
    name: str | None = None,
) -> FakeClient:
    """A fake Videohub answering a probe."""
    client = FakeClient(host)
    client.state.unique_id = unique_id
    client.state.model_name = model
    client.state.friendly_name = name
    return client


async def test_blackmagic_announcement_is_offered_and_added(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """A Videohub announcing itself is offered by name, then added after a probe."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=blackmagic_announcement()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"] == {"name": "Studio router", "host": HOST}

    with patch(PROBE, return_value=device(name="Studio router")):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Studio router"
    assert result["data"] == {CONF_HOST: HOST, CONF_PORT: PORT}
    # The announced id (with colons, lower case) matches the protocol's form.
    assert result["result"].unique_id == UID


async def test_confirm_fails_when_the_hub_does_not_answer(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """Confirming a hub that went away shows an error, and can be retried."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=blackmagic_announcement()
    )
    gone = device()
    gone.fail = True
    with patch(PROBE, return_value=gone):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_known_hub_at_a_new_address_is_followed(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """A hub that got a new IP address updates its entry instead of being offered."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=UID, data={CONF_HOST: HOST, CONF_PORT: PORT})
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=blackmagic_announcement(host=NEW_HOST),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == NEW_HOST


async def test_entry_added_by_hand_moves_to_the_device_id(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """An entry keyed on its address takes the announced id, and is not offered twice."""
    config_entry.add_to_hass(hass)
    assert config_entry.unique_id == HOST

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=blackmagic_announcement()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.unique_id == UID


async def test_announcement_without_unique_id_is_refused(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """A _blackmagic._tcp announcement without an id is not enough to add a hub."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=blackmagic_announcement(unique_id=None),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "invalid_discovery_info"


async def test_ipv6_only_announcement_is_refused(hass: HomeAssistant, mock_setup_entry) -> None:
    """Only IPv4 addresses are followed."""
    info = blackmagic_announcement()
    info.ip_address = ip_address("fe80::1")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ipv4_address"


async def test_videohub_announcement_asks_the_router_who_it_is(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """Without TXT properties, the router itself is probed for its identity."""
    with patch(PROBE, return_value=device(name="Edit suite router")):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=videohub_announcement()
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zeroconf_confirm"
        assert result["description_placeholders"]["name"] == "Edit suite router"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == UID


async def test_atem_router_is_marked_as_built_in(hass: HomeAssistant, mock_setup_entry) -> None:
    """The router inside an ATEM gets its own explanation before it is added."""
    atem = device(unique_id=None, model="ATEM 2 M/E Constellation HD")
    with patch(PROBE, return_value=atem):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_ZEROCONF},
            data=videohub_announcement(name="ATEM 2 M/E Constellation HD"),
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "zeroconf_confirm_built_in"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ATEM 2 M/E Constellation HD"
    # No unique id from this router, so the address is its identity.
    assert result["result"].unique_id == HOST


async def test_videohub_announcement_for_a_known_address_does_not_connect(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry
) -> None:
    """An address that is already set up is not probed at every announcement."""
    config_entry.add_to_hass(hass)
    with patch(PROBE) as probe:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=videohub_announcement()
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert probe.call_count == 0


async def test_videohub_announcement_that_does_not_answer(
    hass: HomeAssistant, mock_setup_entry
) -> None:
    """A router that announces itself but does not answer is not offered."""
    gone = device()
    gone.fail = True
    with patch(PROBE, return_value=gone):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=videohub_announcement()
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_videohub_announcement_with_a_bad_port(hass: HomeAssistant, mock_setup_entry) -> None:
    """An announcement with an impossible port is refused before connecting."""
    info = videohub_announcement()
    info.port = 70000
    with patch(PROBE) as probe:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "invalid_discovery_info"
    assert probe.call_count == 0


async def test_both_announcements_give_one_card(hass: HomeAssistant, mock_setup_entry) -> None:
    """A hub announcing both services is offered once, not twice."""
    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=blackmagic_announcement()
    )
    assert first["type"] is FlowResultType.FORM
    with patch(PROBE, return_value=device()):
        second = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=videohub_announcement()
        )
    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "already_in_progress"
