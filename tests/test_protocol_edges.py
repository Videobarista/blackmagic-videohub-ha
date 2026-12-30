"""Edge cases of the protocol client: outages, misbehaving servers and bad input.

These run the real client against small servers on the loopback address, so
what is tested is what happens on a real network connection.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging

import pytest

from custom_components.blackmagic_videohub import videohub as vh
from custom_components.blackmagic_videohub.videohub import (
    VideohubClient,
    VideohubCommandError,
    VideohubConnectionError,
)

pytestmark = pytest.mark.usefixtures("socket_enabled")

LOGGER = "custom_components.blackmagic_videohub.videohub"

DUMP = (
    "PROTOCOL PREAMBLE:\nVersion: 2.3\n\n"
    "VIDEOHUB DEVICE:\nDevice present: true\nModel name: Hub\n"
    "Video inputs: 4\nVideo outputs: 4\n\n"
    "INPUT LABELS:\n0 A\n1 B\n2 C\n3 D\n\n"
    "VIDEO OUTPUT ROUTING:\n0 0\n1 1\n2 2\n3 3\n\n"
    "VIDEO OUTPUT LOCKS:\n0 U\n1 U\n2 U\n3 U\n\n"
)

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


@pytest.fixture(autouse=True)
def fast_timing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten every wait so outages are tested in seconds, not minutes."""
    monkeypatch.setattr(vh, "RECONNECT_MIN", 0.2)
    monkeypatch.setattr(vh, "RECONNECT_MAX", 0.4)
    monkeypatch.setattr(vh, "DUMP_TIMEOUT", 1)
    monkeypatch.setattr(vh, "COMMAND_TIMEOUT", 0.5)


def answering(payload: str = DUMP, reply: bytes = b"ACK\n\n") -> Handler:
    """A server that sends a dump, then answers every request with `reply`."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(payload.encode())
        await writer.drain()
        try:
            while line := await reader.readline():
                if line in (b"\n", b"\r\n") and reply:
                    writer.write(reply)
                    await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()

    return handle


async def serve(port: int, handler: Handler) -> asyncio.Server:
    """Start a server on the loopback address."""
    return await asyncio.start_server(handler, "127.0.0.1", port)


async def wait_for(condition: Callable[[], bool], timeout: float = 5) -> None:
    """Wait until something is true, or fail the test."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.05)


def info_lines(caplog: pytest.LogCaptureFixture, text: str) -> int:
    """Count the info-level log lines of the client that contain `text`."""
    return sum(
        1
        for record in caplog.records
        if record.name == LOGGER and record.levelno == logging.INFO and text in record.getMessage()
    )


async def test_offline_start_logs_once_each_way(
    unused_tcp_port: int, caplog: pytest.LogCaptureFixture
) -> None:
    """Starting offline stays quiet while retrying, then logs one line when back."""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start_offline()
        await asyncio.sleep(1)  # several failed attempts
        assert not client.connected
        assert info_lines(caplog, "not reachable") == 0  # the caller logged it

        server = await serve(unused_tcp_port, answering())
        await wait_for(lambda: client.connected)
        assert info_lines(caplog, "is back") == 1
        server.close()
    finally:
        await client.async_stop()


async def test_outage_logs_once_however_long_it_lasts(
    unused_tcp_port: int, caplog: pytest.LogCaptureFixture
) -> None:
    """A hub that never answers is reported once, then retried quietly."""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        with pytest.raises(VideohubConnectionError):
            await client.async_start()
        await asyncio.sleep(1.5)  # the supervisor keeps trying
        assert info_lines(caplog, "not reachable") == 1
    finally:
        await client.async_stop()


async def test_silent_server_is_not_a_videohub(unused_tcp_port: int) -> None:
    """A server that accepts but sends nothing is refused after the dump wait."""
    server = await serve(unused_tcp_port, answering(payload="", reply=b""))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        with pytest.raises(VideohubConnectionError, match="no Videohub status dump"):
            await client.async_start()
    finally:
        await client.async_stop()
        server.close()


async def test_rejected_request_is_reported(unused_tcp_port: int) -> None:
    """A NAK raises, and is kept as the device message with the block it was about."""
    server = await serve(unused_tcp_port, answering(reply=b"NAK\n\n"))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        with pytest.raises(VideohubCommandError):
            await client.async_set_route(0, 1)
        assert client.device_message == vh.MESSAGE_REQUEST_REJECTED
        assert client.rejected_block == vh.BLOCK_ROUTING
    finally:
        await client.async_stop()
        server.close()


async def test_unanswered_request_drops_the_connection(unused_tcp_port: int) -> None:
    """No ACK within the timeout means the connection is gone."""
    server = await serve(unused_tcp_port, answering(reply=b""))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        with pytest.raises(VideohubConnectionError):
            await client.async_request_block(vh.BLOCK_ROUTING)
        await wait_for(lambda: not client.connected)
    finally:
        await client.async_stop()
        server.close()


async def test_keepalive_notices_a_dead_hub(
    unused_tcp_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hub that stops answering pings is treated as gone."""
    monkeypatch.setattr(vh, "KEEPALIVE_INTERVAL", 0.2)
    server = await serve(unused_tcp_port, answering(reply=b""))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert client.connected
        await wait_for(lambda: not client.connected)
    finally:
        await client.async_stop()
        server.close()


async def test_sending_while_disconnected_is_refused() -> None:
    """Nothing is written to a connection that does not exist."""
    client = VideohubClient("127.0.0.1", 9)
    client.state.video_inputs = client.state.video_outputs = 4
    with pytest.raises(VideohubConnectionError):
        await client.async_set_route(0, 1)


@pytest.mark.parametrize(
    ("call", "args"),
    [
        ("async_set_route", (9, 0)),
        ("async_set_route", (0, 9)),
        ("async_set_lock", (9, vh.LOCK_OWNED)),
        ("async_set_lock", (0, "X")),
    ],
)
async def test_impossible_commands_are_refused_locally(call: str, args: tuple) -> None:
    """Ports that do not exist and unknown lock states never reach the wire."""
    client = VideohubClient("127.0.0.1", 9)
    client.state.video_inputs = client.state.video_outputs = 4
    with pytest.raises(VideohubCommandError):
        await getattr(client, call)(*args)


async def test_too_long_line_drops_the_connection(
    unused_tcp_port: int, caplog: pytest.LogCaptureFixture
) -> None:
    """A line longer than any Videohub sends is not buffered."""
    payload = DUMP + "INPUT LABELS:\n0 " + "X" * (vh.MAX_LINE_LENGTH * 2) + "\n\n"
    server = await serve(unused_tcp_port, answering(payload=payload))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        await wait_for(lambda: "sent a line over" in caplog.text)
    finally:
        await client.async_stop()
        server.close()


async def test_oversized_block_is_ignored(
    unused_tcp_port: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A block with more lines than any chassis has is dropped whole."""
    # Large enough for the dump's own blocks (header plus four lines).
    monkeypatch.setattr(vh, "MAX_BLOCK_LINES", 6)
    flood = "INPUT LABELS:\n" + "".join(f"{i % 4} FLOOD\n" for i in range(9)) + "\n"
    server = await serve(unused_tcp_port, answering(payload=DUMP + flood))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        await wait_for(lambda: "block of over" in caplog.text)
        assert client.state.input_labels[0] == "A"  # the flood was not applied
        assert client.connected
    finally:
        await client.async_stop()
        server.close()


async def test_unreadable_block_is_logged_once(
    unused_tcp_port: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A parser failure is logged once and never takes the connection down."""
    original = VideohubClient._parse_block

    def fragile(self: VideohubClient, block: list[str]) -> None:
        if block[0].startswith("BROKEN"):
            raise ValueError("cannot parse")
        original(self, block)

    monkeypatch.setattr(VideohubClient, "_parse_block", fragile)
    payload = DUMP + "BROKEN:\n1\n\nBROKEN:\n2\n\n"
    server = await serve(unused_tcp_port, answering(payload=payload))
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        await asyncio.sleep(0.3)
        assert caplog.text.count("Could not understand a block") == 1
        assert client.connected
    finally:
        await client.async_stop()
        server.close()


def test_absurd_port_count_is_clamped_and_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    """A server claiming more ports than any Videohub has is clamped, with one warning."""
    client = VideohubClient("127.0.0.1")
    for _ in range(2):
        client._handle_block(
            [
                "VIDEOHUB DEVICE:",
                "Device present: true",
                "Video inputs: 99999",
                "Video outputs: lots",
            ]
        )
    assert client.state.video_inputs == vh.MAX_PORTS
    assert client.state.video_outputs == 0
    assert caplog.text.count("more than any Videohub has") == 1


def test_junk_lines_are_skipped() -> None:
    """Malformed lines and out-of-range ports are ignored, line by line."""
    client = VideohubClient("127.0.0.1")
    client._handle_block(["stray line without a colon"])
    client._handle_block(["ACK"])  # nothing pending: ignored
    client._handle_block(["INPUT LABELS:", "nospace", "x label", "99999 far away", "1 Fine"])
    client._handle_block(["VIDEO OUTPUT ROUTING:", "0", "a 1", "1 b", "99999 1", "1 99999", "2 3"])
    client._handle_block(["VIDEO OUTPUT LOCKS:", "0", "x U", "99999 U", "1 Z", "2 L"])
    client._handle_block(["VIDEO INPUT STATUS:", "0", "x BNC", "99999 BNC", "3 Optical"])
    assert client.state.input_labels == {1: "Fine"}
    assert client.state.routing == {2: 3}
    assert client.state.locks == {2: "L"}
    assert client.state.input_status == {3: "Optical"}


def test_device_message_clears_when_the_chassis_is_back() -> None:
    """A firmware or chassis message goes away once the hub is ready again."""
    client = VideohubClient("127.0.0.1")
    client._handle_block(["VIDEOHUB DEVICE:", "Device present: false"])
    assert client.device_message == vh.MESSAGE_NO_CHASSIS
    client._handle_block(["VIDEOHUB DEVICE:", "Device present: true", "Video inputs: 2"])
    assert client.device_message is None


def test_listener_can_be_removed_twice() -> None:
    """Removing a listener is safe to repeat."""
    client = VideohubClient("127.0.0.1")
    calls: list[int] = []
    remove = client.add_listener(lambda: calls.append(1))
    remove()
    remove()
    client._notify()
    assert calls == []
