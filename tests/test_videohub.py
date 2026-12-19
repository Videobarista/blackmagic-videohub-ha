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
