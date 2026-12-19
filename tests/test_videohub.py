"""Tests for the protocol client's parsing and limits.

These run against the state mirror directly, without a socket.
"""

from __future__ import annotations

from custom_components.blackmagic_videohub.videohub import (
    MAX_LABEL_LENGTH,
    MAX_PORTS,
    VideohubClient,
    VideohubState,
)


def feed(client: VideohubClient, text: str) -> None:
    """Push protocol text through the block parser, as the reader would."""
    block: list[str] = []
    for line in text.split("\n"):
        if line == "":
            if block:
                client._handle_block(block)
            block = []
            continue
        block.append(line)


# Built from a list so the deliberately empty label on input 3 (a line that
# ends in a space) survives any formatter.
DUMP = "\n".join(
    [
        "PROTOCOL PREAMBLE:",
        "Version: 2.3",
        "",
        "VIDEOHUB DEVICE:",
        "Device present: true",
        "Model name: Blackmagic Smart Videohub",
        "Video inputs: 4",
        "Video outputs: 4",
        "",
        "INPUT LABELS:",
        "0 CAM 1",
        "1 VTR: A",
        "2 ",
        "3 CAM 4",
        "",
        "OUTPUT LABELS:",
        "0 PGM",
        "1 OUT 2",
        "2 OUT 3",
        "3 OUT 4",
        "",
        "VIDEO OUTPUT ROUTING:",
        "0 1",
        "1 0",
        "2 2",
        "3 3",
        "",
        "VIDEO OUTPUT LOCKS:",
        "0 U",
        "1 O",
        "2 L",
        "3 U",
        "",
        "",
    ]
)


def test_full_dump_parsed() -> None:
    """A documented dump lands in the state mirror."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP)
    state = client.state
    assert state.protocol_version == "2.3"
    assert state.device_present
    assert state.model_name == "Blackmagic Smart Videohub"
    assert (state.video_inputs, state.video_outputs) == (4, 4)
    assert state.input_labels[1] == "VTR: A"
    assert state.input_label(2) == "Input 3"  # empty label falls back
    assert state.routing == {0: 1, 1: 0, 2: 2, 3: 3}
    assert state.locks == {0: "U", 1: "O", 2: "L", 3: "U"}


def test_unknown_blocks_and_junk_ignored() -> None:
    """Unknown blocks and malformed lines never break the parser."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP)
    feed(
        client,
        "SOME FUTURE BLOCK:\n0 whatever\n\nVIDEO OUTPUT ROUTING:\n0 abc\nnot-a-number 2\n1 3\n\n",
    )
    assert client.state.routing[0] == 1  # unchanged by the bad line
    assert client.state.routing[1] == 3  # the good line still applied


def test_port_counts_are_clamped() -> None:
    """A server claiming more ports than any Videohub has is clamped."""
    client = VideohubClient("192.0.2.10")
    feed(
        client,
        "VIDEOHUB DEVICE:\nDevice present: true\nModel name: Liar\n"
        "Video inputs: 999999\nVideo outputs: 999999\n\n",
    )
    assert client.state.video_inputs == MAX_PORTS
    assert client.state.video_outputs == MAX_PORTS


def test_labels_are_capped() -> None:
    """A very long label is truncated rather than stored whole."""
    client = VideohubClient("192.0.2.10")
    feed(client, "INPUT LABELS:\n0 " + "Y" * 5000 + "\n\n")
    assert len(client.state.input_labels[0]) == MAX_LABEL_LENGTH


def test_needs_update_reported_as_device_message() -> None:
    """Incompatible firmware becomes a message, not a log line."""
    client = VideohubClient("192.0.2.10")
    feed(client, "VIDEOHUB DEVICE:\nDevice present: needs_update\n\n")
    assert client.state.present == "needs_update"
    assert not client.state.device_present
    assert client.device_message is not None
    assert "firmware" in client.device_message


def test_no_device_attached() -> None:
    """A server with no chassis says so."""
    client = VideohubClient("192.0.2.10")
    feed(client, "VIDEOHUB DEVICE:\nDevice present: false\n\n")
    assert not client.state.device_present
    assert client.device_message == "No Videohub chassis is attached to this server"


def test_unfitted_ports_excluded() -> None:
    """Ports with no card fitted are left out of the usable lists."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP)
    feed(
        client,
        "VIDEO INPUT STATUS:\n0 BNC\n1 Optical\n2 None\n3 BNC\n\n"
        "VIDEO OUTPUT STATUS:\n0 BNC\n1 BNC\n2 BNC\n3 None\n\n",
    )
    assert client.state.usable_inputs() == [0, 1, 3]
    assert client.state.usable_outputs() == [0, 1, 2]
    assert client.state.input_fitted(1) is True  # optical is fitted
    assert client.state.input_fitted(2) is False


def test_default_label_detection() -> None:
    """Factory labels are recognised so they can be hidden."""
    state = VideohubState()
    state.video_inputs = 4
    state.input_labels = {0: "Input 1", 1: "CAM 2", 2: "", 3: "Input 99"}
    assert state.input_is_default_label(0) is True
    assert state.input_is_default_label(1) is False
    assert state.input_is_default_label(2) is True
    # "Input 99" on port 4 is a deliberate name, not the factory default.
    assert state.input_is_default_label(3) is False
    assert state.usable_inputs(hide_default_labels=True) == [1, 3]


def test_default_label_filter_never_empties_the_list() -> None:
    """If nothing is labelled, the filter steps aside."""
    state = VideohubState()
    state.video_inputs = 3
    state.input_labels = {0: "Input 1", 1: "Input 2", 2: "Input 3"}
    assert state.usable_inputs(hide_default_labels=True) == [0, 1, 2]


def test_layout_round_trip() -> None:
    """A cached layout restores the entity set while the hub is offline."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP)
    feed(client, "VIDEO OUTPUT STATUS:\n0 BNC\n1 BNC\n2 BNC\n3 None\n\n")

    cold = VideohubState()
    cold.apply_layout(client.state.layout())
    assert cold.video_inputs == 4
    assert cold.video_outputs == 4
    assert cold.output_label(0) == "PGM"
    assert cold.usable_outputs() == [0, 1, 2]


# A protocol 2.8 dump laid out like the capture of a real Smart Videohub
# CleanSwitch 12x12: unique id and friendly name, locks before routing, then
# CONFIGURATION and an END PRELUDE marker.
DUMP_28 = "\n".join(
    [
        "PROTOCOL PREAMBLE:",
        "Version: 2.8",
        "",
        "VIDEOHUB DEVICE:",
        "Device present: true",
        "Model name: Smart Videohub CleanSwitch 12x12",
        "Friendly name: Studio router",
        "Unique ID: 7c2e0d0000aa",
        "Video inputs: 2",
        "Video processing units: 0",
        "Video outputs: 2",
        "Video monitoring outputs: 0",
        "Serial ports: 0",
        "",
        "INPUT LABELS:",
        "0 HyperDeck 1",
        "1 Camera 1",
        "",
        "OUTPUT LABELS:",
        "0 Teranex AV 1",
        "1 SmartScope Duo",
        "",
        "VIDEO OUTPUT LOCKS:",
        "0 U",
        "1 U",
        "",
        "VIDEO OUTPUT ROUTING:",
        "0 1",
        "1 0",
        "",
        "CONFIGURATION:",
        "Take Mode: false",
        "",
        "END PRELUDE:",
        "",
        "",
    ]
)


def test_protocol_28_dump_parsed() -> None:
    """Newer firmware's identity, name and configuration are read."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP_28)
    state = client.state
    assert state.protocol_version == "2.8"
    assert state.unique_id == "7C2E0D0000AA"  # normalised to upper case
    assert state.friendly_name == "Studio router"
    assert state.display_name == "Studio router"
    assert state.take_mode is False
    assert state.routing == {0: 1, 1: 0}
    assert state.locks == {0: "U", 1: "U"}


def test_display_name_falls_back_to_model() -> None:
    """Without a friendly name the model names the hub."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP)
    assert client.state.friendly_name is None
    assert client.state.display_name == "Blackmagic Smart Videohub"


def test_dump_complete_waits_for_routing_when_locks_come_first() -> None:
    """On 2.8 firmware locks arrive first; the dump is not done until routing."""
    client = VideohubClient("192.0.2.10")
    head, _, _ = DUMP_28.partition("VIDEO OUTPUT ROUTING:")
    feed(client, head)
    assert client.state.locks == {0: "U", 1: "U"}
    assert not client._dumped.is_set()
    feed(client, "VIDEO OUTPUT ROUTING:\n0 1\n1 0\n\n")
    assert client._dumped.is_set()


def test_dump_complete_in_published_order() -> None:
    """On 2.3 firmware routing comes first; the dump is done after the locks."""
    client = VideohubClient("192.0.2.10")
    head, _, _ = DUMP.partition("VIDEO OUTPUT LOCKS:")
    feed(client, head)
    assert client.state.routing
    assert not client._dumped.is_set()
    feed(client, "VIDEO OUTPUT LOCKS:\n0 U\n\n")
    assert client._dumped.is_set()


def test_end_prelude_completes_the_dump() -> None:
    """The END PRELUDE marker ends the dump whatever came before it."""
    client = VideohubClient("192.0.2.10")
    feed(client, "PROTOCOL PREAMBLE:\nVersion: 2.8\n\nEND PRELUDE:\n\n")
    assert client._dumped.is_set()


def test_bad_unique_id_is_ignored() -> None:
    """A unique id that is not a short run of letters and digits is not trusted."""
    client = VideohubClient("192.0.2.10")
    for bad in ("", "a b c d", "x" * 64, "7C2E;rm", "ab"):
        feed(
            client,
            "VIDEOHUB DEVICE:\nDevice present: true\nModel name: Hub\n"
            f"Unique ID: {bad}\nVideo inputs: 1\nVideo outputs: 1\n\n",
        )
        assert client.state.unique_id is None, bad


def test_layout_keeps_identity() -> None:
    """The cached layout carries the unique id and friendly name."""
    client = VideohubClient("192.0.2.10")
    feed(client, DUMP_28)
    cold = VideohubState()
    cold.apply_layout(client.state.layout())
    assert cold.unique_id == "7C2E0D0000AA"
    assert cold.display_name == "Studio router"
