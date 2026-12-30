"""Client for the Blackmagic Videohub Ethernet Protocol v2.3.

Standalone on purpose: no Home Assistant imports, so this module can be
reused or split off into its own package later.

Written against the published protocol v2.3 and checked against a capture of
a real Smart Videohub CleanSwitch running protocol 2.8, which adds a unique
id, a friendly name, a CONFIGURATION block and an END PRELUDE marker, and
sends its locks before its routing.

The Videohub Server pushes a status update to every connected client whenever
a route, label or lock changes, so this client never polls. It keeps one TCP
connection open, mirrors the server state, and treats everything the device
sends as untrusted input: lengths are capped, unknown blocks are ignored up to
the trailing blank line, and a parse failure is logged once instead of on
every packet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import re

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 9990

CONNECT_TIMEOUT = 10
DUMP_TIMEOUT = 20
COMMAND_TIMEOUT = 5
KEEPALIVE_INTERVAL = 15
RECONNECT_MIN = 2
RECONNECT_MAX = 60

# The largest Videohub Blackmagic makes is the Universal Videohub 288, so a
# server claiming more ports than this is either broken or not a Videohub.
MAX_PORTS = 288
# A label field on a Videohub is far shorter than this; the cap just stops a
# hostile server from growing our state without bound.
MAX_LABEL_LENGTH = 255
# One protocol line is a number and a short label. Anything longer is refused
# before it is buffered.
MAX_LINE_LENGTH = 4096
# A full dump of a 288 port chassis is a few hundred lines per block.
MAX_BLOCK_LINES = 2048

LOCK_UNLOCKED = "U"
LOCK_OWNED = "O"
LOCK_LOCKED = "L"
LOCK_FORCE = "F"

PRESENT_TRUE = "true"
PRESENT_FALSE = "false"
PRESENT_NEEDS_UPDATE = "needs_update"

PORT_STATUS_NONE = "None"

# What the device itself reported that a user may want to see. Fixed keys, so
# Home Assistant can translate them; None means there is nothing to report.
MESSAGE_FIRMWARE_UPDATE = "firmware_update_needed"
MESSAGE_NO_CHASSIS = "no_chassis"
MESSAGE_REQUEST_REJECTED = "request_rejected"
DEVICE_MESSAGES = (MESSAGE_FIRMWARE_UPDATE, MESSAGE_NO_CHASSIS, MESSAGE_REQUEST_REJECTED)

BLOCK_PREAMBLE = "PROTOCOL PREAMBLE"
BLOCK_DEVICE = "VIDEOHUB DEVICE"
BLOCK_INPUT_LABELS = "INPUT LABELS"
BLOCK_OUTPUT_LABELS = "OUTPUT LABELS"
BLOCK_ROUTING = "VIDEO OUTPUT ROUTING"
BLOCK_LOCKS = "VIDEO OUTPUT LOCKS"
BLOCK_INPUT_STATUS = "VIDEO INPUT STATUS"
BLOCK_OUTPUT_STATUS = "VIDEO OUTPUT STATUS"
BLOCK_CONFIGURATION = "CONFIGURATION"
BLOCK_END_PRELUDE = "END PRELUDE"

# Newer firmware reports a unique id (the chassis' MAC address on the units
# seen so far). Anything that is not a short run of letters and digits is
# ignored rather than trusted as an identity.
_UNIQUE_ID = re.compile(r"^[A-Za-z0-9]{4,32}$")

# Labels a Videohub ships with, which mean "nothing is patched here yet".
_DEFAULT_LABEL = re.compile(r"^(?:input|output|monitor(?:ing)?)\s*0*(\d+)$", re.IGNORECASE)


class VideohubError(Exception):
    """Base error for this module."""


class VideohubConnectionError(VideohubError):
    """The connection is unusable."""


class VideohubCommandError(VideohubError):
    """The Videohub answered NAK, or the command was refused locally."""


@dataclass
class VideohubState:
    """Mirror of the Videohub Server state."""

    protocol_version: str | None = None
    present: str | None = None
    model_name: str | None = None
    # Protocol 2.8 and later; None on firmware that does not report them.
    unique_id: str | None = None
    friendly_name: str | None = None
    take_mode: bool | None = None
    video_inputs: int = 0
    video_outputs: int = 0
    input_labels: dict[int, str] = field(default_factory=dict)
    output_labels: dict[int, str] = field(default_factory=dict)
    routing: dict[int, int] = field(default_factory=dict)
    locks: dict[int, str] = field(default_factory=dict)
    # Only Universal Videohubs report these; empty means "not reported".
    input_status: dict[int, str] = field(default_factory=dict)
    output_status: dict[int, str] = field(default_factory=dict)

    @property
    def device_present(self) -> bool:
        """Return True when a usable chassis is attached to the server."""
        return self.present == PRESENT_TRUE

    @property
    def display_name(self) -> str:
        """Return the name the user gave the hub, else its model."""
        return self.friendly_name or self.model_name or "Videohub"

    def input_label(self, index: int) -> str:
        """Return an input's label, with a fallback for an empty one."""
        return self.input_labels.get(index) or f"Input {index + 1}"

    def output_label(self, index: int) -> str:
        """Return an output's label, with a fallback for an empty one."""
        return self.output_labels.get(index) or f"Output {index + 1}"

    def input_fitted(self, index: int) -> bool:
        """Return False only when the server says this input has no card."""
        return self.input_status.get(index, "") != PORT_STATUS_NONE

    def output_fitted(self, index: int) -> bool:
        """Return False only when the server says this output has no card."""
        return self.output_status.get(index, "") != PORT_STATUS_NONE

    def input_is_default_label(self, index: int) -> bool:
        """Return True when an input still carries its factory label."""
        label = self.input_labels.get(index)
        if not label:
            return True
        match = _DEFAULT_LABEL.match(label.strip())
        return bool(match) and match.group(1) == str(index + 1)

    def usable_inputs(self, hide_default_labels: bool = False) -> list[int]:
        """Return the inputs worth offering as a source."""
        inputs = [i for i in range(self.video_inputs) if self.input_fitted(i)]
        if not hide_default_labels:
            return inputs
        named = [i for i in inputs if not self.input_is_default_label(i)]
        # Never hand back an empty dropdown: if nothing is labelled, the
        # filter is doing more harm than good.
        return named or inputs

    def usable_outputs(self) -> list[int]:
        """Return the outputs that physically exist."""
        return [i for i in range(self.video_outputs) if self.output_fitted(i)]

    def layout(self) -> dict[str, object]:
        """Return what decides the entity set, for caching between restarts."""
        return {
            "model_name": self.model_name,
            "unique_id": self.unique_id,
            "friendly_name": self.friendly_name,
            "video_inputs": self.video_inputs,
            "video_outputs": self.video_outputs,
            "input_labels": {str(k): v for k, v in self.input_labels.items()},
            "output_labels": {str(k): v for k, v in self.output_labels.items()},
            "input_status": {str(k): v for k, v in self.input_status.items()},
            "output_status": {str(k): v for k, v in self.output_status.items()},
        }

    def apply_layout(self, stored: dict[str, object]) -> None:
        """Restore a cached layout, so entities exist while the hub is off."""
        model = stored.get("model_name")
        self.model_name = model if isinstance(model, str) else None
        self.unique_id = _unique_id(stored.get("unique_id"))
        friendly = stored.get("friendly_name")
        self.friendly_name = _text(friendly) if isinstance(friendly, str) else None
        self.video_inputs = _clamp_ports(stored.get("video_inputs"))
        self.video_outputs = _clamp_ports(stored.get("video_outputs"))
        for key, target in (
            ("input_labels", self.input_labels),
            ("output_labels", self.output_labels),
            ("input_status", self.input_status),
            ("output_status", self.output_status),
        ):
            value = stored.get(key)
            if not isinstance(value, dict):
                continue
            for index, text in value.items():
                if str(index).isdigit() and isinstance(text, str):
                    target[int(index)] = text[:MAX_LABEL_LENGTH]


class VideohubClient:
    """One persistent TCP connection to a Videohub Server."""

    def __init__(self, host: str, port: int = DEFAULT_PORT, monitor_only: bool = False) -> None:
        """Initialise the client."""
        self.host = host
        self.port = port
        self.monitor_only = monitor_only
        self.state = VideohubState()
        self.connected = False
        # Last thing the device itself told us that a user may want to see,
        # rather than something for the Home Assistant log: one of
        # DEVICE_MESSAGES, or None. For a rejected request, the block it was.
        self.device_message: str | None = None
        self.rejected_block: str | None = None

        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._supervisor_task: asyncio.Task | None = None
        self._pending: asyncio.Future[bool] | None = None
        self._command_lock = asyncio.Lock()
        self._dumped = asyncio.Event()
        # Blocks seen since this connection opened, to tell when the initial
        # dump is complete whatever order the firmware sends it in.
        self._seen: set[str] = set()
        self._lost = asyncio.Event()
        self._stopping = False
        self._listeners: list[Callable[[], None]] = []
        self._offline_logged = False
        self._parse_error_logged = False
        self._clamped_logged = False

    # ------------------------------------------------------------------ API

    def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback fired on every state change; returns a remover."""
        self._listeners.append(callback)

        def _remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _remove

    async def async_start(self) -> None:
        """Connect once, raising on failure, then keep the connection alive."""
        try:
            await self._async_connect()
        except VideohubConnectionError:
            # Even a failed first attempt gets a supervisor that keeps trying,
            # so a hub that is switched on later is picked up without reloading
            # the entry. A caller that gives up calls async_stop.
            self._lost.set()
            raise
        finally:
            if not self._stopping and self._supervisor_task is None:
                self._supervisor_task = asyncio.create_task(self._async_supervise())

    async def async_start_offline(self) -> None:
        """Start the reconnect loop without requiring the hub to answer now.

        The caller has already logged that the hub is unreachable, so the
        reconnect loop stays quiet until the hub is back (one line each way).
        """
        self._offline_logged = True
        self._lost.set()
        if self._supervisor_task is None:
            self._supervisor_task = asyncio.create_task(self._async_supervise())

    async def async_stop(self) -> None:
        """Tear everything down and wait for it, leaving no task behind."""
        self._stopping = True
        tasks = [
            task
            for task in (self._supervisor_task, self._keepalive_task, self._reader_task)
            if task is not None
        ]
        self._supervisor_task = self._keepalive_task = self._reader_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            # Cancelling only asks; without awaiting, the reconnect loop would
            # outlive the config entry and keep dialling the hub.
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._async_close()

    async def async_set_route(self, output: int, source: int) -> None:
        """Route an input to a video output. Both are zero based."""
        self._guard_write()
        if not 0 <= output < self.state.video_outputs:
            raise VideohubCommandError(f"Output {output + 1} does not exist")
        if not 0 <= source < self.state.video_inputs:
            raise VideohubCommandError(f"Input {source + 1} does not exist")
        await self._async_send(BLOCK_ROUTING, [f"{output} {source}"])

    async def async_set_lock(self, output: int, lock: str) -> None:
        """Set a video output's lock to 'O', 'U' or 'F'."""
        self._guard_write()
        if lock not in {LOCK_OWNED, LOCK_UNLOCKED, LOCK_FORCE}:
            raise VideohubCommandError(f"Unknown lock state {lock!r}")
        if not 0 <= output < self.state.video_outputs:
            raise VideohubCommandError(f"Output {output + 1} does not exist")
        await self._async_send(BLOCK_LOCKS, [f"{output} {lock}"])

    async def async_request_block(self, block: str) -> None:
        """Ask the server to resend one status block in full."""
        await self._async_send(block, [])

    async def async_ping(self) -> None:
        """Send the protocol's no-op, used as a keepalive."""
        await self._async_send("PING", [])

    def _guard_write(self) -> None:
        """Refuse any change while monitor-only is on."""
        if self.monitor_only:
            raise VideohubCommandError(
                "This Videohub is set to monitor only; remove that option to control it"
            )

    # ----------------------------------------------------------- connection

    @staticmethod
    async def _async_cancel(task: asyncio.Task | None) -> None:
        """Cancel a task and wait for it, so none is left running."""
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _async_connect(self) -> None:
        """Open the socket and wait for the initial status dump."""
        # A reconnect must not orphan the previous connection's helpers: the
        # old keepalive can still be mid-sleep and would outlive this one.
        await self._async_cancel(self._reader_task)
        await self._async_cancel(self._keepalive_task)
        self._reader_task = self._keepalive_task = None

        self._dumped.clear()
        self._seen.clear()
        self._lost.clear()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, limit=MAX_LINE_LENGTH),
                CONNECT_TIMEOUT,
            )
        except (TimeoutError, OSError) as err:
            raise VideohubConnectionError(
                f"Cannot connect to {self.host}:{self.port}: {err}"
            ) from err

        self._reader_task = asyncio.create_task(self._async_read_loop())
        try:
            await asyncio.wait_for(self._dumped.wait(), DUMP_TIMEOUT)
        except TimeoutError as err:
            await self._async_close()
            raise VideohubConnectionError(
                f"{self.host}:{self.port} accepted the connection but sent no "
                "Videohub status dump; is this really a Videohub Server?"
            ) from err

        self.connected = True
        if self._offline_logged:
            _LOGGER.info("Videohub at %s is back", self.host)
            self._offline_logged = False
        self._keepalive_task = asyncio.create_task(self._async_keepalive())
        self._notify()

    async def _async_close(self) -> None:
        """Close the socket, tolerating a socket that is already broken."""
        self.connected = False
        writer = self._writer
        self._reader = self._writer = None
        if writer is None:
            return
        writer.close()
        try:
            await writer.wait_closed()
        except (TimeoutError, OSError) as err:
            _LOGGER.debug("Error while closing %s: %s", self.host, err)

    async def _async_supervise(self) -> None:
        """Reconnect with exponential backoff whenever the connection drops."""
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
            except asyncio.CancelledError:
                raise
            if self._stopping:
                return
            try:
                await self._async_connect()
            except VideohubConnectionError as err:
                if not self._offline_logged:
                    _LOGGER.info(
                        "Videohub at %s is not reachable (%s); its entities stay "
                        "unavailable until it is back",
                        self.host,
                        err,
                    )
                    self._offline_logged = True
                else:
                    _LOGGER.debug("Reconnect to %s failed: %s", self.host, err)
                delay = min(delay * 2, RECONNECT_MAX)
                self._lost.set()
            else:
                delay = RECONNECT_MIN

    async def _async_keepalive(self) -> None:
        """Ping periodically, so a silently dead socket is noticed."""
        while True:
            try:
                await asyncio.sleep(KEEPALIVE_INTERVAL)
                await self.async_ping()
            except asyncio.CancelledError:
                raise
            except VideohubError as err:
                _LOGGER.debug("Keepalive failed for %s: %s", self.host, err)
                self._mark_lost()
                return

    def _mark_lost(self) -> None:
        """Flag the connection as gone and wake the supervisor."""
        if self._pending is not None and not self._pending.done():
            self._pending.set_exception(VideohubConnectionError("Connection lost"))
        self._lost.set()

    # -------------------------------------------------------------- reading

    async def _async_read_loop(self) -> None:
        """Assemble incoming lines into blocks and dispatch them."""
        reader = self._reader
        if reader is None:
            return
        block: list[str] = []
        overflowing = False
        try:
            while True:
                try:
                    raw = await reader.readline()
                except ValueError:
                    # A line longer than MAX_LINE_LENGTH. Not a Videohub; drop
                    # the connection rather than buffering whatever this is.
                    _LOGGER.warning(
                        "Videohub at %s sent a line over %d bytes; dropping the connection",
                        self.host,
                        MAX_LINE_LENGTH,
                    )
                    return
                if not raw:
                    return
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if block and not overflowing:
                        self._handle_block(block)
                    block = []
                    overflowing = False
                    continue
                if len(block) >= MAX_BLOCK_LINES:
                    if not overflowing:
                        _LOGGER.warning(
                            "Videohub at %s sent a block of over %d lines; ignoring it",
                            self.host,
                            MAX_BLOCK_LINES,
                        )
                    overflowing = True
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
        """Dispatch one protocol block, surviving anything odd inside it."""
        try:
            self._parse_block(block)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - device data must never kill the loop
            if not self._parse_error_logged:
                _LOGGER.exception(
                    "Could not understand a block from the Videohub at %s; "
                    "ignoring this and any further unreadable blocks",
                    self.host,
                )
                self._parse_error_logged = True

    def _parse_block(self, block: list[str]) -> None:
        """Parse one protocol block into the state mirror."""
        header = block[0].strip()
        body = block[1:]

        if header in ("ACK", "NAK"):
            if self._pending is not None and not self._pending.done():
                self._pending.set_result(header == "ACK")
            return

        if not header.endswith(":"):
            return  # Unknown line outside a block; ignore it.

        name = header[:-1].strip()
        changed = True

        if name == BLOCK_PREAMBLE:
            version = _kv(body).get("Version")
            self.state.protocol_version = _text(version)
        elif name == BLOCK_DEVICE:
            self._parse_device(_kv(body))
        elif name == BLOCK_INPUT_LABELS:
            self._parse_labels(body, self.state.input_labels)
        elif name == BLOCK_OUTPUT_LABELS:
            self._parse_labels(body, self.state.output_labels)
        elif name == BLOCK_ROUTING:
            self._parse_routing(body)
        elif name == BLOCK_LOCKS:
            self._parse_locks(body)
        elif name == BLOCK_INPUT_STATUS:
            self._parse_status(body, self.state.input_status)
        elif name == BLOCK_OUTPUT_STATUS:
            self._parse_status(body, self.state.output_status)
        elif name == BLOCK_CONFIGURATION:
            take_mode = _kv(body).get("Take Mode", "").strip().lower()
            self.state.take_mode = {"true": True, "false": False}.get(take_mode)
        elif name == BLOCK_END_PRELUDE:
            changed = False
        else:
            changed = False  # A block we do not use; ignored to the blank line.

        self._seen.add(name)
        self._check_dump_complete()
        if changed:
            self._notify()

    def _check_dump_complete(self) -> None:
        """Release the initial-dump wait once routing and locks are both known.

        Protocol 2.3 sends routing before locks; a 2.8 CleanSwitch sends locks
        first and ends with END PRELUDE. Waiting for both, or for the marker,
        means no entity starts without knowing what it is watching.
        """
        if self._dumped.is_set():
            return
        if BLOCK_END_PRELUDE in self._seen or {BLOCK_ROUTING, BLOCK_LOCKS} <= self._seen:
            self._dumped.set()

    def _parse_device(self, values: dict[str, str]) -> None:
        """Store the device information block."""
        present = values.get("Device present", "").strip().replace(" ", "_").lower()
        self.state.present = present or None
        if present == PRESENT_NEEDS_UPDATE:
            self.device_message = MESSAGE_FIRMWARE_UPDATE
        elif present == PRESENT_FALSE:
            self.device_message = MESSAGE_NO_CHASSIS
        elif present == PRESENT_TRUE and self.device_message in (
            MESSAGE_FIRMWARE_UPDATE,
            MESSAGE_NO_CHASSIS,
        ):
            self.device_message = None

        if present != PRESENT_TRUE:
            # No further blocks follow, so release anyone waiting on the dump.
            self._dumped.set()
            return

        self.state.model_name = _text(values.get("Model name"))
        self.state.friendly_name = _text(values.get("Friendly name"))
        self.state.unique_id = _unique_id(values.get("Unique ID"))
        self.state.video_inputs = self._ports(values.get("Video inputs"), "inputs")
        self.state.video_outputs = self._ports(values.get("Video outputs"), "outputs")

    def _ports(self, value: str | None, what: str) -> int:
        """Parse and clamp a port count."""
        count = _clamp_ports(value)
        try:
            raw = int(str(value).strip())
        except (TypeError, ValueError):
            return count
        if raw > MAX_PORTS and not self._clamped_logged:
            _LOGGER.warning(
                "Videohub at %s reports %d video %s, more than any Videohub has; using %d",
                self.host,
                raw,
                what,
                MAX_PORTS,
            )
            self._clamped_logged = True
        return count

    def _parse_labels(self, body: list[str], target: dict[int, str]) -> None:
        """Parse '<index> <label>' lines, capping index and length."""
        for line in body:
            index_text, separator, label = line.partition(" ")
            if not separator or not index_text.isdigit():
                continue
            index = int(index_text)
            if index >= MAX_PORTS:
                continue
            target[index] = label.strip()[:MAX_LABEL_LENGTH]

    def _parse_routing(self, body: list[str]) -> None:
        """Parse routing lines, ignoring sources that cannot exist."""
        for line in body:
            index_text, separator, value_text = line.partition(" ")
            value_text = value_text.strip()
            if not separator or not index_text.isdigit() or not value_text.isdigit():
                continue
            index, value = int(index_text), int(value_text)
            if index >= MAX_PORTS or value >= MAX_PORTS:
                continue
            self.state.routing[index] = value

    def _parse_locks(self, body: list[str]) -> None:
        """Parse lock lines, keeping only the documented states."""
        for line in body:
            index_text, separator, value_text = line.partition(" ")
            value = value_text.strip().upper()
            if not separator or not index_text.isdigit():
                continue
            index = int(index_text)
            if index >= MAX_PORTS:
                continue
            if value not in {LOCK_UNLOCKED, LOCK_OWNED, LOCK_LOCKED}:
                continue
            self.state.locks[index] = value

    def _parse_status(self, body: list[str], target: dict[int, str]) -> None:
        """Parse hardware status lines ('BNC', 'Optical' or 'None')."""
        for line in body:
            index_text, separator, value_text = line.partition(" ")
            if not separator or not index_text.isdigit():
                continue
            index = int(index_text)
            if index >= MAX_PORTS:
                continue
            target[index] = value_text.strip()[:MAX_LABEL_LENGTH]

    def _notify(self) -> None:
        """Fire every listener."""
        for callback in list(self._listeners):
            callback()

    # -------------------------------------------------------------- writing

    async def _async_send(self, header: str, lines: list[str]) -> None:
        """Send one block and wait for its ACK or NAK."""
        writer = self._writer
        if writer is None or not self.connected:
            raise VideohubConnectionError(f"Not connected to {self.host}")

        payload = f"{header}:\n" + "".join(f"{line}\n" for line in lines) + "\n"
        async with self._command_lock:
            loop = asyncio.get_running_loop()
            self._pending = loop.create_future()
            try:
                writer.write(payload.encode())
                await writer.drain()
                acknowledged = await asyncio.wait_for(self._pending, COMMAND_TIMEOUT)
            except (TimeoutError, OSError) as err:
                self._mark_lost()
                raise VideohubConnectionError(f"Sending to {self.host} failed: {err}") from err
            finally:
                self._pending = None

        if not acknowledged:
            self.device_message = MESSAGE_REQUEST_REJECTED
            self.rejected_block = header
            self._notify()
            raise VideohubCommandError(f"The Videohub rejected: {header} {lines}")


def _kv(body: list[str]) -> dict[str, str]:
    """Parse 'Key: value' lines."""
    values: dict[str, str] = {}
    for line in body:
        key, separator, value = line.partition(":")
        if separator:
            values[key.strip()] = value.strip()
    return values


def _text(value: str | None) -> str | None:
    """Return a trimmed, length-capped string, or None when empty."""
    if value is None:
        return None
    trimmed = value.strip()[:MAX_LABEL_LENGTH]
    return trimmed or None


def normalize_unique_id(value: object) -> str | None:
    """Return a unique id in one canonical form, or None when it looks wrong.

    The same id reaches us two ways: in the protocol dump (protocol 2.8) and in
    the mDNS announcement, which some Blackmagic devices write with colons. Both
    become upper case without separators, so they compare equal.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip().replace(":", "").replace("-", "")
    if not _UNIQUE_ID.match(cleaned):
        return None
    return cleaned.upper()


_unique_id = normalize_unique_id


def _clamp_ports(value: object) -> int:
    """Return a port count between 0 and MAX_PORTS."""
    try:
        count = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(0, min(count, MAX_PORTS))
