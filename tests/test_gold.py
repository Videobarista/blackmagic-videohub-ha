"""Tests for the Silver and Gold pieces: translations, icons, errors and repairs."""

from __future__ import annotations

from datetime import timedelta
import importlib
import json
from pathlib import Path
import re
import struct
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
import yaml

from custom_components.blackmagic_videohub import PLATFORMS
from custom_components.blackmagic_videohub.const import (
    DOMAIN,
    ISSUE_FIRMWARE_UPDATE,
    LABEL_RELOAD_DELAY,
    SERVICE_FORCE_UNLOCK,
    SERVICE_REFRESH,
    SERVICE_ROUTE,
)
from custom_components.blackmagic_videohub.videohub import (
    VideohubCommandError,
    VideohubConnectionError,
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
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import FakeClient

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / DOMAIN
STRINGS = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
ICONS = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_REFERENCE = re.compile(rf"^\[%key:component::{DOMAIN}::([a-z0-9_:]+)%\]$")


def _lookup(path: str) -> Any:
    """Return the strings.json value a reference points to."""
    node: Any = STRINGS
    for part in path.split("::"):
        node = node[part]
    return node


def _resolve(node: Any) -> Any:
    """Return strings.json with every reference replaced by its text."""
    if isinstance(node, dict):
        return {key: _resolve(value) for key, value in node.items()}
    if match := _REFERENCE.match(node):
        return _lookup(match.group(1))
    return node


RESOLVED = _resolve(STRINGS)

OUT1 = "select.blackmagic_smart_videohub_01_out_1"
LOCK1 = "switch.blackmagic_smart_videohub_01_out_1_lock"
STATUS = "sensor.blackmagic_smart_videohub_device_status"
MESSAGE = "sensor.blackmagic_smart_videohub_device_message"


def _shape(node: Any) -> Any:
    """Return the keys of a translation file, with the placeholders of each text."""
    if isinstance(node, dict):
        return {key: _shape(value) for key, value in node.items()}
    return sorted(_PLACEHOLDER.findall(node))


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def test_english_translation_matches_strings() -> None:
    """translations/en.json is strings.json with its references written out.

    Home Assistant reads only translations/ for a custom integration and does
    not resolve references there, so en.json must hold the full text.
    """
    text = (INTEGRATION / "translations" / "en.json").read_text(encoding="utf-8")
    assert "[%key:" not in text
    assert json.loads(text) == RESOLVED


def test_references_point_to_text() -> None:
    """Every reference in strings.json points to a text, not to another reference."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, str) and node.startswith("[%key:"):
            match = _REFERENCE.match(node)
            assert match, node
            found.append(match.group(1))

    walk(STRINGS)
    assert found
    for path in found:
        target = _lookup(path)
        assert isinstance(target, str)
        assert not target.startswith("[%key:"), path


def test_flow_strings_are_not_duplicated() -> None:
    """Config and options flow texts appear once; repeats are references.

    Mirrors the duplicate check hassfest runs on strings.json.
    """
    seen: dict[tuple[str, str], str] = {}
    for flow in ("config", "options"):
        flow_strings = STRINGS.get(flow, {})
        texts: list[tuple[str, str, str]] = []
        for step_id, step in flow_strings.get("step", {}).items():
            if "description" in step:
                texts.append(("description", step["description"], f"{flow}.step.{step_id}"))
            for kind in ("data", "data_description"):
                for field, value in step.get(kind, {}).items():
                    texts.append((kind, value, f"{flow}.step.{step_id}.{kind}.{field}"))
        for kind in ("abort", "error"):
            for key, value in flow_strings.get(kind, {}).items():
                texts.append(("message", value, f"{flow}.{kind}.{key}"))
        for kind, value, where in texts:
            if _REFERENCE.match(value):
                continue
            assert (kind, value) not in seen, f"{where} repeats {seen[(kind, value)]}"
            seen[(kind, value)] = where


def test_dutch_translation_is_complete() -> None:
    """Every English text has a Dutch one, with the same placeholders."""
    dutch = json.loads((INTEGRATION / "translations" / "nl.json").read_text(encoding="utf-8"))
    assert _shape(dutch) == _shape(RESOLVED)


def test_every_icon_belongs_to_a_translated_entity() -> None:
    """icons.json only names entities and actions that exist."""
    for platform, keys in ICONS["entity"].items():
        for key in keys:
            assert key in STRINGS["entity"][platform], f"{platform}.{key}"
    assert set(ICONS["services"]) == set(STRINGS["services"])


def test_every_translation_key_in_code_exists() -> None:
    """Every translation_key the code raises or creates is in strings.json."""
    known = set(STRINGS["exceptions"]) | set(STRINGS["issues"])
    for platform in STRINGS["entity"].values():
        known |= set(platform)
    for path in INTEGRATION.glob("*.py"):
        for key in re.findall(r'translation_key[=:]\s*"(\w+)"', path.read_text(encoding="utf-8")):
            assert key in known, f"{path.name}: {key}"


def test_every_platform_limits_parallel_updates() -> None:
    """Each platform declares PARALLEL_UPDATES."""
    for platform in PLATFORMS:
        module = importlib.import_module(f"custom_components.{DOMAIN}.{platform.value}")
        assert module.PARALLEL_UPDATES == 0, platform


def test_code_holds_no_icons_or_fixed_names() -> None:
    """Names and icons come from strings.json and icons.json only."""
    for path in INTEGRATION.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "_attr_icon" not in source, path.name
        assert "icon=" not in source, path.name
        assert "def icon" not in source, path.name
        assert "_attr_name =" not in source, path.name
        assert "def name" not in source, path.name


def test_quality_scale_claims_gold_honestly() -> None:
    """No rule is left to do, and every exemption says why."""
    rules = yaml.safe_load((INTEGRATION / "quality_scale.yaml").read_text(encoding="utf-8"))
    assert rules["rules"]
    for name, rule in rules["rules"].items():
        status = rule if isinstance(rule, str) else rule["status"]
        assert status in ("done", "exempt"), name
        if status == "exempt":
            assert rule.get("comment"), name


def test_manifest_store_keys() -> None:
    """Category, connectivity and discovery are declared as looked up."""
    assert MANIFEST["categories"] == ["media_entertainment"]
    assert MANIFEST["connectivity"] == ["network"]
    assert MANIFEST["codeowners"] == ["@Videobarista"]
    assert {"documentation", "issue_tracker", "version"} <= set(MANIFEST)
    assert {"type": "_blackmagic._tcp.local.", "properties": {"class": "videohub"}} in MANIFEST[
        "zeroconf"
    ]
    assert "_videohub._tcp.local." in MANIFEST["zeroconf"]


def _png_size(path: Path) -> tuple[int, int]:
    """Return the width and height of a PNG file."""
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", path.name
    return struct.unpack(">II", header[16:24])


def test_brand_folder_holds_only_home_assistant_images() -> None:
    """brand/ has the icon at the sizes Home Assistant uses, and nothing else."""
    brand = INTEGRATION / "brand"
    assert {path.name for path in brand.iterdir()} == {"icon.png", "icon@2x.png"}
    assert _png_size(brand / "icon.png") == (256, 256)
    assert _png_size(brand / "icon@2x.png") == (512, 512)


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


async def test_actions_exist_without_a_videohub(hass: HomeAssistant) -> None:
    """The actions are registered when the integration loads, not per entry."""
    assert await async_setup_component(hass, DOMAIN, {})
    for action in (SERVICE_ROUTE, SERVICE_REFRESH, SERVICE_FORCE_UNLOCK):
        assert hass.services.has_service(DOMAIN, action), action


async def test_every_entity_has_a_translated_name(
    hass: HomeAssistant, setup_integration, config_entry: MockConfigEntry
) -> None:
    """All entities, enabled or not, are named through a translation key."""
    entries = er.async_entries_for_config_entry(er.async_get(hass), config_entry.entry_id)
    assert entries
    for entry in entries:
        assert entry.translation_key, entry.entity_id
        assert entry.translation_key in STRINGS["entity"][entry.domain], entry.entity_id


async def test_output_names_follow_the_labels(hass: HomeAssistant, setup_integration) -> None:
    """Outputs are named "<number> <label>" and their locks "<number> <label> lock"."""
    assert hass.states.get(OUT1).attributes["friendly_name"] == "Blackmagic Smart Videohub 01 OUT 1"
    assert (
        hass.states.get(LOCK1).attributes["friendly_name"]
        == "Blackmagic Smart Videohub 01 OUT 1 lock"
    )


async def test_fixed_facts_are_disabled_by_default(
    hass: HomeAssistant, setup_integration, config_entry: MockConfigEntry
) -> None:
    """Model, protocol version and port counts start disabled."""
    registry = er.async_get(hass)
    for key in ("model_name", "protocol_version", "video_inputs", "video_outputs"):
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{config_entry.entry_id}_{key}")
        assert entity_id is not None, key
        assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_device_status_and_message_are_translatable_states(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """Status and message are enum sensors with fixed, translated states."""
    assert hass.states.get(STATUS).state == "ready"
    assert hass.states.get(MESSAGE).state == "none"

    setup_integration.device_message = "request_rejected"
    setup_integration.rejected_block = "VIDEO OUTPUT ROUTING"
    setup_integration.notify()
    await hass.async_block_till_done()
    message = hass.states.get(MESSAGE)
    assert message.state == "request_rejected"
    assert message.attributes["rejected_block"] == "VIDEO OUTPUT ROUTING"


async def test_unknown_lock_is_shown_as_unknown(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """A lock the hub has not reported is unknown, never "unlocked"."""
    del setup_integration.state.locks[0]
    setup_integration.notify()
    await hass.async_block_till_done()
    assert hass.states.get(LOCK1).state == "unavailable"
    attributes = hass.states.get(OUT1).attributes
    assert attributes["locked"] is None
    assert attributes["locked_by"] is None


async def test_own_lock_also_blocks_routing(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """A lock held by Home Assistant itself also stops a route until released."""
    setup_integration.state.locks[0] = "O"
    setup_integration.notify()
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "02: CAM 2"},
            blocking=True,
        )
    assert caught.value.translation_key == "output_locked"
    assert setup_integration.routes == []


# ---------------------------------------------------------------------------
# Translated errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (VideohubCommandError("NAK"), "command_rejected"),
        (VideohubConnectionError("gone"), "not_connected"),
    ],
)
async def test_routing_errors_are_translated(
    hass: HomeAssistant, setup_integration: FakeClient, error: Exception, key: str
) -> None:
    """A failing route reaches the user as a translated error."""
    setup_integration.command_error = error
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "02: CAM 2"},
            blocking=True,
        )
    assert caught.value.translation_domain == DOMAIN
    assert caught.value.translation_key == key


async def test_lock_and_refresh_errors_are_translated(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """Lock and refresh failures are translated too."""
    setup_integration.command_error = VideohubCommandError("NAK")
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: LOCK1}, blocking=True
        )
    assert caught.value.translation_key == "command_rejected"

    setup_integration.command_error = VideohubConnectionError("gone")
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            DOMAIN, SERVICE_REFRESH, {ATTR_ENTITY_ID: OUT1}, blocking=True
        )
    assert caught.value.translation_key == "not_connected"


async def test_foreign_lock_refusal_is_translated(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """Switching off somebody else's lock says to use force unlock."""
    setup_integration.state.locks[0] = "L"
    setup_integration.notify()
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: LOCK1}, blocking=True
        )
    assert caught.value.translation_key == "locked_by_other"


async def test_monitor_only_refusal_is_translated(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """With monitor only on, a change is refused before anything is sent."""
    setup_integration.monitor_only = True
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: OUT1, ATTR_OPTION: "02: CAM 2"},
            blocking=True,
        )
    assert caught.value.translation_key == "monitor_only"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, SERVICE_FORCE_UNLOCK, {ATTR_ENTITY_ID: LOCK1}, blocking=True
        )
    assert setup_integration.routes == []
    assert setup_integration.set_locks == []


async def test_input_without_a_card_is_refused(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """Routing an empty card slot is refused with a translated message."""
    setup_integration.state.input_status = {0: "BNC", 1: "None", 2: "BNC", 3: "BNC"}
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            DOMAIN, SERVICE_ROUTE, {ATTR_ENTITY_ID: OUT1, "input": "2"}, blocking=True
        )
    assert caught.value.translation_key == "input_not_fitted"


async def test_unreadable_option_is_refused(hass: HomeAssistant, setup_integration) -> None:
    """An option that holds no input number is refused."""
    entity = hass.data["entity_components"][SELECT_DOMAIN].get_entity(OUT1)
    with pytest.raises(ServiceValidationError) as caught:
        await entity.async_select_option("not an option")
    assert caught.value.translation_key == "invalid_option"


async def test_setup_failure_is_translated(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_client: FakeClient
) -> None:
    """A Videohub never reached before fails setup with a translated reason."""
    from custom_components.blackmagic_videohub import async_setup_entry
    from homeassistant.exceptions import ConfigEntryNotReady

    fake_client.fail = True
    config_entry.add_to_hass(hass)
    with (
        patch("custom_components.blackmagic_videohub.VideohubClient", return_value=fake_client),
        pytest.raises(ConfigEntryNotReady) as caught,
    ):
        await async_setup_entry(hass, config_entry)
    assert caught.value.translation_key == "cannot_connect"


# ---------------------------------------------------------------------------
# Repairs, renaming and the cached layout
# ---------------------------------------------------------------------------


async def test_firmware_update_raises_and_clears_a_repair_issue(
    hass: HomeAssistant, setup_integration: FakeClient, config_entry: MockConfigEntry
) -> None:
    """A hub that needs a firmware update shows a repair issue until it is fixed."""
    issues = ir.async_get(hass)
    issue_id = f"{ISSUE_FIRMWARE_UPDATE}_{config_entry.entry_id}"
    assert issues.async_get_issue(DOMAIN, issue_id) is None

    setup_integration.state.present = "needs_update"
    setup_integration.notify()
    await hass.async_block_till_done()
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == ISSUE_FIRMWARE_UPDATE
    assert issue.translation_placeholders == {"name": config_entry.title}

    setup_integration.state.present = "true"
    setup_integration.notify()
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, issue_id) is None


async def test_removing_the_entry_removes_its_repair_issue(
    hass: HomeAssistant, setup_integration: FakeClient, config_entry: MockConfigEntry
) -> None:
    """The issue does not outlive the Videohub it was about."""
    setup_integration.state.present = "needs_update"
    setup_integration.notify()
    await hass.async_block_till_done()
    await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    issue_id = f"{ISSUE_FIRMWARE_UPDATE}_{config_entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_renamed_output_renames_its_entities(
    hass: HomeAssistant, setup_integration: FakeClient
) -> None:
    """A label changed on the Videohub renames the entity, once the edits settle."""
    setup_integration.state.output_labels[0] = "PG"
    setup_integration.notify()
    setup_integration.state.output_labels[0] = "PGM"
    setup_integration.notify()
    await hass.async_block_till_done()
    # Still the old name while the operator may be typing.
    assert hass.states.get(OUT1).attributes["friendly_name"].endswith("01 OUT 1")

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=LABEL_RELOAD_DELAY + 1))
    await hass.async_block_till_done()
    assert hass.states.get(OUT1).attributes["friendly_name"] == "Blackmagic Smart Videohub 01 PGM"


async def test_changed_layout_is_cached(
    hass: HomeAssistant, setup_integration: FakeClient, hass_storage: dict[str, Any]
) -> None:
    """What the hub reports is kept, so the next offline start uses it."""
    setup_integration.state.input_labels[2] = "Graphics"
    setup_integration.notify()
    await hass.async_block_till_done()
    stored = next(value for key, value in hass_storage.items() if key.startswith(DOMAIN))
    assert stored["data"]["input_labels"]["2"] == "Graphics"
