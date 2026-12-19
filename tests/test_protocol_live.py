"""Protocol tests against the bundled Videohub simulator.

These open a real socket to a simulator on the loopback address, so the
connection, dump, acknowledgement, push and reconnect paths are covered the
way they behave on a real Videohub rather than through a mock.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

import pytest

from custom_components.blackmagic_videohub import videohub as vh
from custom_components.blackmagic_videohub.videohub import (
    VideohubClient,
    VideohubCommandError,
    VideohubConnectionError,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import videohub_sim  # noqa: E402

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def start_sim(port: int, *args: str):
    """Start a simulator on the loopback address and return its server."""
    sim_args = videohub_sim.parse_args(["--host", "127.0.0.1", "--port", str(port), *args])
    hub = videohub_sim.Hub(sim_args)
    server = await asyncio.start_server(
        lambda r, w: videohub_sim.Client(hub, r, w).run(), "127.0.0.1", port
    )
    return hub, server


async def stop_sim(server) -> None:
    """Close a simulator without waiting on its still-open handlers."""
    server.close()


@pytest.fixture
def quick_backoff(monkeypatch: pytest.MonkeyPatch):
    """Shorten the reconnect backoff so a test does not wait a minute."""
    monkeypatch.setattr(vh, "RECONNECT_MIN", 1)
    monkeypatch.setattr(vh, "DUMP_TIMEOUT", 5)


async def test_dump_and_route(unused_tcp_port: int) -> None:
    """Connect, read the dump, route, and see the change echoed back."""
    _hub, server = await start_sim(unused_tcp_port, "--inputs", "20", "--outputs", "20")
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert client.connected
        assert client.state.protocol_version == "2.8"  # the simulator default
        assert (client.state.video_inputs, client.state.video_outputs) == (20, 20)
        assert len(client.state.locks) == 20

        await client.async_set_route(4, 17)
        await asyncio.sleep(0.3)
        assert client.state.routing[4] == 17
    finally:
        await client.async_stop()
        await stop_sim(server)


async def test_push_from_another_client(unused_tcp_port: int) -> None:
    """A route changed by other software arrives without polling."""
    _hub, server = await start_sim(unused_tcp_port, "--inputs", "8", "--outputs", "8")
    watcher = VideohubClient("127.0.0.1", unused_tcp_port)
    other = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await watcher.async_start()
        await other.async_start()
        await other.async_set_route(2, 5)
        await asyncio.sleep(0.4)
        assert watcher.state.routing[2] == 5
    finally:
        await other.async_stop()
        await watcher.async_stop()
        await stop_sim(server)


async def test_lock_held_elsewhere(unused_tcp_port: int) -> None:
    """A port locked by another address refuses routes until it is forced."""
    _hub, server = await start_sim(
        unused_tcp_port, "--inputs", "8", "--outputs", "8", "--foreign-lock", "3"
    )
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert client.state.locks[3] == vh.LOCK_LOCKED

        before = client.state.routing[3]
        await client.async_set_route(3, 1)
        await asyncio.sleep(0.3)
        assert client.state.routing[3] == before  # the server refused it

        await client.async_set_lock(3, vh.LOCK_FORCE)
        await asyncio.sleep(0.3)
        assert client.state.locks[3] == vh.LOCK_UNLOCKED

        await client.async_set_route(3, 1)
        await asyncio.sleep(0.3)
        assert client.state.routing[3] == 1
    finally:
        await client.async_stop()
        await stop_sim(server)


async def test_fitted_ports_on_a_universal_videohub(unused_tcp_port: int) -> None:
    """Ports without a card fitted are left out of the usable lists."""
    _hub, server = await start_sim(
        unused_tcp_port,
        "--inputs",
        "64",
        "--outputs",
        "64",
        "--cards",
        "--missing-inputs",
        "8",
        "--missing-outputs",
        "4",
    )
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert len(client.state.usable_inputs()) == 56
        assert len(client.state.usable_outputs()) == 60
    finally:
        await client.async_stop()
        await stop_sim(server)


async def test_no_chassis_attached(unused_tcp_port: int) -> None:
    """A server with incompatible firmware reports it as a device message."""
    _hub, server = await start_sim(unused_tcp_port, "--device-present", "needs_update")
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert not client.state.device_present
        assert client.device_message is not None
    finally:
        await client.async_stop()
        await stop_sim(server)


async def test_monitor_only_sends_nothing(unused_tcp_port: int) -> None:
    """Monitor only reads the hub but refuses every change."""
    _hub, server = await start_sim(unused_tcp_port, "--inputs", "8", "--outputs", "8")
    client = VideohubClient("127.0.0.1", unused_tcp_port, monitor_only=True)
    try:
        await client.async_start()
        assert client.state.video_outputs == 8
        with pytest.raises(VideohubCommandError):
            await client.async_set_route(0, 1)
        with pytest.raises(VideohubCommandError):
            await client.async_set_lock(0, vh.LOCK_OWNED)
    finally:
        await client.async_stop()
        await stop_sim(server)


async def test_nothing_listening(unused_tcp_port: int, quick_backoff) -> None:
    """An address with nothing on it fails cleanly."""
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    with pytest.raises(VideohubConnectionError):
        await client.async_start()
    await client.async_stop()


async def test_reconnects_after_the_hub_returns(unused_tcp_port: int, quick_backoff) -> None:
    """A dropped connection comes back by itself, with the state re-read."""
    _hub, server = await start_sim(unused_tcp_port, "--inputs", "4", "--outputs", "4")
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        assert client.connected

        # Drop every client first: closing the server waits on its handlers.
        for sim_client in list(_hub.clients):
            sim_client.writer.close()
        await stop_sim(server)
        await asyncio.sleep(0.8)
        assert not client.connected

        _hub2, server2 = await start_sim(unused_tcp_port, "--inputs", "4", "--outputs", "4")
        for _ in range(30):
            await asyncio.sleep(0.4)
            if client.connected:
                break
        assert client.connected
        assert len(client.state.routing) == 4
        await stop_sim(server2)
    finally:
        await client.async_stop()


@pytest.mark.parametrize("protocol", ["2.3", "2.8"])
async def test_routing_known_when_start_returns(unused_tcp_port: int, protocol: str) -> None:
    """Entities never start without routing, whichever order the dump uses."""
    _hub, server = await start_sim(
        unused_tcp_port, "--protocol", protocol, "--inputs", "6", "--outputs", "6"
    )
    client = VideohubClient("127.0.0.1", unused_tcp_port)
    try:
        await client.async_start()
        # No sleep: the state must be complete the moment start returns.
        assert len(client.state.routing) == 6
        assert len(client.state.locks) == 6
        if protocol == "2.8":
            assert client.state.unique_id == "7C2E0D0000AA"
            assert client.state.take_mode is False
        else:
            assert client.state.unique_id is None
    finally:
        await client.async_stop()
        await stop_sim(server)
