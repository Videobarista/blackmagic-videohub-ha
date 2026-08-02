"""Asyncio client for the Blackmagic Videohub Ethernet Protocol v2.3.

Standalone: this module has no Home Assistant imports so it can be reused or
split off into a separate package later.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 9990

CONNECT_TIMEOUT = 10
DUMP_TIMEOUT = 15
COMMAND_TIMEOUT = 5
KEEPALIVE_INTERVAL = 15
RECONNECT_MIN = 2
RECONNECT_MAX = 60

LOCK_UNLOCKED = "U"
LOCK_OWNED = "O"
LOCK_LOCKED = "L"
LOCK_FORCE = "F"

PRESENT_TRUE = "true"

# Blocks we care about. Everything else is ignored, per the protocol docs.
BLOCK_PREAMBLE = "PROTOCOL PREAMBLE"
BLOCK_DEVICE = "VIDEOHUB DEVICE"
BLOCK_INPUT_LABELS = "INPUT LABELS"
BLOCK_OUTPUT_LABELS = "OUTPUT LABELS"
BLOCK_ROUTING = "VIDEO OUTPUT ROUTING"
BLOCK_LOCKS = "VIDEO OUTPUT LOCKS"


class VideohubError(Exception):
    """Base error."""


class VideohubConnectionError(VideohubError):
    """Raised when the connection is unusable."""


class VideohubCommandError(VideohubError):
    """Raised when the Videohub answers NAK."""


@dataclass
class VideohubState:
    """Cached mirror of the Videohub Server state."""

    protocol_version: str | None = None
    present: str | None = None
    model_name: str | None = None
    video_inputs: int = 0
    video_outputs: int = 0
    input_labels: dict[int, str] = field(default_factory=dict)
    output_labels: dict[int, str] = field(default_factory=dict)
    routing: dict[int, int] = field(default_factory=dict)
    locks: dict[int, str] = field(default_factory=dict)

    @property
    def device_present(self) -> bool:
        """Return True when a Videohub is attached and usable."""
        return self.present == PRESENT_TRUE

    def input_label(self, index: int) -> str:
        """Return the label of an input, with a sane fallback."""
        return self.input_labels.get(index) or f"Input {index + 1}"

    def output_label(self, index: int) -> str:
        """Return the label of an output, with a sane fallback."""
        return self.output_labels.get(index) or f"Output {index + 1}"


class VideohubClient:
    """One persistent TCP connection to a Videohub Server.

    The protocol pushes updates to every connected client, so routes changed by
    other software (or the front panel) arrive here without polling.
    """

    def __init__(self, host: str, port: int = DEFAULT_PORT) -> None:
        """Initialise the client."""
        self.host = host
        self.port = port
        self.state = VideohubState()
        self.connected = False

        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._supervisor_task: asyncio.Task | None = None
        self._pending: asyncio.Future[bool] | None = None
        self._command_lock = asyncio.Lock()
        self._dumped = asyncio.Event()
        self._lost = asyncio.Event()
        self._stopping = False
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ API

    def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback fired on every state change. Returns a remover."""
        self._listeners.append(callback)

        def _remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _remove

    async def async_start(self) -> None:
        """Connect once (raising on failure) and keep the connection alive."""
        await self._async_connect()
        self._supervisor_task = asyncio.create_task(self._async_supervise())

    async def async_stop(self) -> None:
        """Tear everything down."""
        self._stopping = True
        for task in (self._supervisor_task, self._keepalive_task, self._reader_task):
            if task:
                task.cancel()
        await self._async_close()

    async def async_set_route(self, output: int, source: int) -> None:
        """Route an input to an output (both zero based)."""
        await self._async_send(BLOCK_ROUTING, [f"{output} {source}"])

    async def async_set_lock(self, output: int, lock: str) -> None:
        """Set the lock state of an output ('O', 'U' or 'F')."""
        await self._async_send(BLOCK_LOCKS, [f"{output} {lock}"])

    async def async_ping(self) -> None:
        """No-op command used as keepalive."""
        await self._async_send("PING", [])

    # ----------------------------------------------------------- connection

    async def _async_connect(self) -> None:
        """Open the socket and wait for the initial status dump."""
        self._dumped.clear()
        self._lost.clear()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT
            )
        except (OSError, asyncio.TimeoutError) as err:
            raise VideohubConnectionError(
                f"Cannot connect to {self.host}:{self.port}: {err}"
            ) from err

        self._reader_task = asyncio.create_task(self._async_read_loop())
        try:
            await asyncio.wait_for(self._dumped.wait(), DUMP_TIMEOUT)
        except asyncio.TimeoutError as err:
            await self._async_close()
            raise VideohubConnectionError("No status dump received") from err

        self.connected = True
        self._keepalive_task = asyncio.create_task(self._async_keepalive())
        self._notify()

    async def _async_close(self) -> None:
        """Close the socket, ignoring errors."""
        self.connected = False
        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (OSError, asyncio.CancelledError):
                pass
        self._reader = self._writer = None

    async def _async_supervise(self) -> None:
        """Reconnect with backoff whenever the connection drops."""
        delay = RECONNECT_MIN
        while not self._stopping:
            await self._lost.wait()
            if self._stopping:
                return
            self.connected = False
            self._notify()
            await self._async_close()
            try:
                await asyncio.sleep(delay)
                await self._async_connect()
            except VideohubConnectionError as err:
                _LOGGER.debug("Reconnect to %s failed: %s", self.host, err)
                delay = min(delay * 2, RECONNECT_MAX)
                self._lost.set()
            else:
                _LOGGER.info("Reconnected to Videohub at %s", self.host)
                delay = RECONNECT_MIN

    async def _async_keepalive(self) -> None:
        """Ping periodically so a silently dead socket is noticed."""
        while True:
            await asyncio.sleep(KEEPALIVE_INTERVAL)
            try:
                await self.async_ping()
            except VideohubError:
                _LOGGER.debug("Keepalive failed for %s", self.host)
                self._lost.set()
                return

    def _mark_lost(self) -> None:
        """Flag the connection as gone."""
        if self._pending and not self._pending.done():
            self._pending.set_exception(VideohubConnectionError("Connection lost"))
        self._lost.set()

    # -------------------------------------------------------------- reading

    async def _async_read_loop(self) -> None:
        """Assemble incoming lines into blocks."""
        assert self._reader is not None
        block: list[str] = []
        try:
            while True:
                raw = await self._reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if block:
                        self._handle_block(block)
                        block = []
                    continue
                block.append(line)
        except (OSError, asyncio.IncompleteReadError) as err:
            _LOGGER.debug("Read error on %s: %s", self.host, err)
        except asyncio.CancelledError:
            raise
        finally:
            if not self._stopping:
                self._mark_lost()

    def _handle_block(self, block: list[str]) -> None:
        """Dispatch one protocol block."""
        header = block[0].strip()
        body = block[1:]

        if header in ("ACK", "NAK"):
            if self._pending and not self._pending.done():
                self._pending.set_result(header == "ACK")
            return

        if not header.endswith(":"):
            return  # Unknown block, ignore up to the blank line.

        name = header[:-1].strip()
        changed = True

        if name == BLOCK_PREAMBLE:
            self.state.protocol_version = _kv(body).get("Version")
        elif name == BLOCK_DEVICE:
            self._parse_device(_kv(body))
        elif name == BLOCK_INPUT_LABELS:
            _parse_labels(body, self.state.input_labels)
        elif name == BLOCK_OUTPUT_LABELS:
            _parse_labels(body, self.state.output_labels)
        elif name == BLOCK_ROUTING:
            _parse_ints(body, self.state.routing)
            self._dumped.set()
        elif name == BLOCK_LOCKS:
            _parse_strs(body, self.state.locks)
        else:
            changed = False

        if changed:
            self._notify()

    def _parse_device(self, values: dict[str, str]) -> None:
        """Store the device information block."""
        # Firmware writes "needs_update"; normalise any stray spacing.
        present = values.get("Device present", "").replace(" ", "")
        self.state.present = present or None
        self.state.model_name = values.get("Model name")
        self.state.video_inputs = _int(values.get("Video inputs"))
        self.state.video_outputs = _int(values.get("Video outputs"))
        if not self.state.device_present:
            # No further blocks follow, so unblock the initial dump wait.
            self._dumped.set()

    def _notify(self) -> None:
        """Fire all listeners."""
        for callback in list(self._listeners):
            callback()

    # -------------------------------------------------------------- writing

    async def _async_send(self, header: str, lines: list[str]) -> None:
        """Send one block and wait for ACK/NAK."""
        if not self._writer:
            raise VideohubConnectionError("Not connected")

        payload = f"{header}:\n" + "".join(f"{line}\n" for line in lines) + "\n"
        async with self._command_lock:
            loop = asyncio.get_running_loop()
            self._pending = loop.create_future()
            try:
                self._writer.write(payload.encode())
                await self._writer.drain()
                acknowledged = await asyncio.wait_for(self._pending, COMMAND_TIMEOUT)
            except (OSError, asyncio.TimeoutError) as err:
                self._mark_lost()
                raise VideohubConnectionError(f"Send failed: {err}") from err
            finally:
                self._pending = None

        if not acknowledged:
            raise VideohubCommandError(f"Videohub rejected: {header} {lines}")


def _kv(body: list[str]) -> dict[str, str]:
    """Parse 'Key: value' lines."""
    values: dict[str, str] = {}
    for line in body:
        key, sep, value = line.partition(":")
        if sep:
            values[key.strip()] = value.strip()
    return values


def _parse_labels(body: list[str], target: dict[int, str]) -> None:
    """Parse '<index> <label>' lines."""
    for line in body:
        index, sep, label = line.partition(" ")
        if sep and index.isdigit():
            target[int(index)] = label.strip()


def _parse_ints(body: list[str], target: dict[int, int]) -> None:
    """Parse '<index> <number>' lines."""
    for line in body:
        index, sep, value = line.partition(" ")
        if sep and index.isdigit() and value.strip().isdigit():
            target[int(index)] = int(value.strip())


def _parse_strs(body: list[str], target: dict[int, str]) -> None:
    """Parse '<index> <token>' lines."""
    for line in body:
        index, sep, value = line.partition(" ")
        if sep and index.isdigit():
            target[int(index)] = value.strip()


def _int(value: str | None) -> int:
    """Best effort int conversion."""
    try:
        return int(value or 0)
    except ValueError:
        return 0
