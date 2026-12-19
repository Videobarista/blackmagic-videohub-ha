#!/usr/bin/env python3
"""Videohub Server simulator, for developing and testing without hardware.

Serves the Blackmagic Videohub Ethernet Protocol v2.3 on TCP 9990 so Home
Assistant can add and control a Videohub that does not physically exist.

It speaks the protocol the way the documentation describes it: a full status
dump on connect, status updates pushed to *every* connected client, ACK/NAK
per request, locks owned per client IP, and a blank-line-terminated block
format. That makes it useful for exactly the things that are hard to test on
borrowed hardware: a 64x64 chassis, duplicate labels, locks held by another
client, a device that disappears, and routes changed by other software.

Examples
--------
    # A 20x20 Smart Videohub on the default port, speaking protocol 2.8 the way
    # a real CleanSwitch does (unique id, locks before routing, END PRELUDE)
    python3 videohub_sim.py

    # The same, but strictly as the published v2.3 document describes it
    python3 videohub_sim.py --protocol 2.3

    # A 64x64 Universal Videohub with two empty input cards
    python3 videohub_sim.py --inputs 64 --outputs 64 \
        --model "Blackmagic Universal Videohub 288" --cards --missing-inputs 8

    # Change a route every 10 seconds, as if another operator were working
    python3 videohub_sim.py --churn 10

    # Pretend no chassis is attached to the server
    python3 videohub_sim.py --device-present false

Press Ctrl-C to stop. Nothing is written to disk.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import random
import sys

PROTOCOL_VERSIONS = ("2.3", "2.8")

LOCK_UNLOCKED = "U"
LOCK_OWNED = "O"
LOCK_LOCKED = "L"
LOCK_FORCE = "F"

# Blocks a client is allowed to change.
WRITABLE = {
    "INPUT LABELS",
    "OUTPUT LABELS",
    "MONITORING OUTPUT LABELS",
    "SERIAL PORT LABELS",
    "VIDEO OUTPUT ROUTING",
    "VIDEO MONITORING OUTPUT ROUTING",
    "SERIAL PORT ROUTING",
    "VIDEO OUTPUT LOCKS",
    "MONITORING OUTPUT LOCKS",
    "SERIAL PORT LOCKS",
    "SERIAL PORT DIRECTIONS",
}

# Hardware status blocks are server-only; a client sending them is ignored.
READ_ONLY = {"VIDEO INPUT STATUS", "VIDEO OUTPUT STATUS", "SERIAL PORT STATUS"}

SERIAL_DIRECTIONS = ("control", "slave", "auto")


class Hub:
    """The simulated Videohub state."""

    def __init__(self, args: argparse.Namespace) -> None:
        """Build the initial state from the command line."""
        self.args = args
        self.model = args.model
        self.protocol = args.protocol
        # Protocol 2.8, as captured from a real Smart Videohub CleanSwitch:
        # unique id and friendly name in the device block, locks sent before
        # routing, then CONFIGURATION and an END PRELUDE marker.
        self.modern = args.protocol != "2.3"
        self.unique_id = args.unique_id
        self.friendly_name = args.friendly_name or args.model
        self.take_mode = False
        self.present = args.device_present
        self.inputs = args.inputs
        self.outputs = args.outputs
        self.monitors = args.monitoring_outputs
        self.serials = args.serial_ports

        self.input_labels = [self._label(args.input_label, i) for i in range(self.inputs)]
        self.output_labels = [self._label(args.output_label, i) for i in range(self.outputs)]
        self.monitor_labels = [f"Monitor {i + 1}" for i in range(self.monitors)]
        self.serial_labels = [f"Deck {i + 1}" for i in range(self.serials)]

        # Duplicate labels happen all the time in real racks; make sure the
        # client under test has to cope with them.
        if args.duplicate_labels and self.inputs >= 4:
            self.input_labels[1] = self.input_labels[0]
            self.input_labels[3] = "VTR: A/B"

        self.routing = [i % max(self.inputs, 1) for i in range(self.outputs)]
        self.monitor_routing = [0 for _ in range(self.monitors)]
        self.serial_routing = [i for i in range(self.serials)]

        self.locks = [LOCK_UNLOCKED] * self.outputs
        self.monitor_locks = [LOCK_UNLOCKED] * self.monitors
        self.serial_locks = [LOCK_UNLOCKED] * self.serials
        self.lock_owner: dict[tuple[str, int], str] = {}

        self.serial_dirs = [SERIAL_DIRECTIONS[i % 3] for i in range(self.serials)]

        # Universal Videohubs report which ports actually have a card fitted.
        self.cards = args.cards
        self.input_status = ["BNC"] * self.inputs
        self.output_status = ["BNC"] * self.outputs
        self.serial_status = ["RS422"] * self.serials
        for i in range(min(args.missing_inputs, self.inputs)):
            self.input_status[self.inputs - 1 - i] = "None"
        for i in range(min(args.missing_outputs, self.outputs)):
            self.output_status[self.outputs - 1 - i] = "None"
        if args.optical_inputs:
            for i in range(min(args.optical_inputs, self.inputs)):
                if self.input_status[i] == "BNC":
                    self.input_status[i] = "Optical"

        # A port locked by somebody who is not us, so force-unlock is testable.
        if args.foreign_lock is not None and 0 <= args.foreign_lock < self.outputs:
            self.locks[args.foreign_lock] = LOCK_LOCKED
            self.lock_owner[("video", args.foreign_lock)] = "10.0.0.99"

        self.clients: list[Client] = []

    @staticmethod
    def _label(template: str, index: int) -> str:
        """Render a label template, where {n} is the 1-based port number."""
        return template.replace("{n}", str(index + 1))

    # ------------------------------------------------------------- rendering

    def block(self, name: str, lines: list[str]) -> str:
        """Render one protocol block."""
        return f"{name}:\n" + "".join(f"{line}\n" for line in lines) + "\n"

    def indexed(self, name: str, values: list) -> str:
        """Render a block of '<index> <value>' lines."""
        return self.block(name, [f"{i} {v}" for i, v in enumerate(values)])

    def device_block(self) -> str:
        """Render the VIDEOHUB DEVICE block."""
        if self.present != "true":
            return self.block("VIDEOHUB DEVICE", [f"Device present: {self.present}"])
        lines = [
            "Device present: true",
            f"Model name: {self.model}",
            *(
                [f"Friendly name: {self.friendly_name}", f"Unique ID: {self.unique_id}"]
                if self.modern
                else []
            ),
            f"Video inputs: {self.inputs}",
            "Video processing units: 0",
            f"Video outputs: {self.outputs}",
            f"Video monitoring outputs: {self.monitors}",
            f"Serial ports: {self.serials}",
        ]
        return self.block("VIDEOHUB DEVICE", lines)

    def locks_for(self, client: Client | None, kind: str, locks: list[str]) -> list[str]:
        """Render locks from this client's point of view ('O' only for its own)."""
        out = []
        for index, lock in enumerate(locks):
            if lock == LOCK_UNLOCKED:
                out.append(LOCK_UNLOCKED)
                continue
            owner = self.lock_owner.get((kind, index))
            mine = client is not None and owner == client.peer
            out.append(LOCK_OWNED if mine else LOCK_LOCKED)
        return out

    def preamble(self) -> str:
        """Render the PROTOCOL PREAMBLE block."""
        return self.block("PROTOCOL PREAMBLE", [f"Version: {self.protocol}"])

    def configuration(self) -> str:
        """Render the CONFIGURATION block (protocol 2.8)."""
        return self.block("CONFIGURATION", [f"Take Mode: {str(self.take_mode).lower()}"])

    def dump(self, client: Client) -> str:
        """Render the full status dump sent on connect."""
        parts = [self.preamble(), self.device_block()]
        if self.present != "true":
            if self.modern:
                parts.append(self.block("END PRELUDE", []))
            return "".join(parts)

        parts.append(self.indexed("INPUT LABELS", self.input_labels))
        parts.append(self.indexed("OUTPUT LABELS", self.output_labels))
        if self.monitors:
            parts.append(self.indexed("MONITORING OUTPUT LABELS", self.monitor_labels))
        if self.serials:
            parts.append(self.indexed("SERIAL PORT LABELS", self.serial_labels))

        routing = [self.indexed("VIDEO OUTPUT ROUTING", self.routing)]
        if self.monitors:
            routing.append(self.indexed("VIDEO MONITORING OUTPUT ROUTING", self.monitor_routing))
        if self.serials:
            routing.append(self.indexed("SERIAL PORT ROUTING", self.serial_routing))

        locks = [self.indexed("VIDEO OUTPUT LOCKS", self.locks_for(client, "video", self.locks))]
        if self.monitors:
            locks.append(
                self.indexed(
                    "MONITORING OUTPUT LOCKS",
                    self.locks_for(client, "monitor", self.monitor_locks),
                )
            )
        if self.serials:
            locks.append(
                self.indexed(
                    "SERIAL PORT LOCKS",
                    self.locks_for(client, "serial", self.serial_locks),
                )
            )

        # The published v2.3 order is routing then locks; the captured 2.8
        # CleanSwitch sends its locks first. A client must cope with both.
        parts.extend(locks + routing if self.modern else routing + locks)
        if self.serials:
            parts.append(self.indexed("SERIAL PORT DIRECTIONS", self.serial_dirs))

        if self.cards:
            parts.append(self.indexed("VIDEO INPUT STATUS", self.input_status))
            parts.append(self.indexed("VIDEO OUTPUT STATUS", self.output_status))
            if self.serials:
                parts.append(self.indexed("SERIAL PORT STATUS", self.serial_status))

        if self.modern:
            parts.append(self.configuration())
            parts.append(self.block("END PRELUDE", []))

        return "".join(parts)

    # -------------------------------------------------------------- pushing

    def push(self, name: str, changes: dict[int, object], kind: str | None = None) -> None:
        """Send a status update for changed items to every connected client.

        Lock blocks are rendered per client, because 'O' means "yours".
        """
        for client in list(self.clients):
            if kind is not None:
                lines = []
                for index in sorted(changes):
                    state = changes[index]
                    if state == LOCK_UNLOCKED:
                        lines.append(f"{index} {LOCK_UNLOCKED}")
                        continue
                    owner = self.lock_owner.get((kind, index))
                    mine = owner == client.peer
                    lines.append(f"{index} {LOCK_OWNED if mine else LOCK_LOCKED}")
                client.send(self.block(name, lines))
            else:
                lines = [f"{index} {changes[index]}" for index in sorted(changes)]
                client.send(self.block(name, lines))


class Client:
    """One connected protocol client."""

    def __init__(
        self, hub: Hub, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Initialise the client."""
        self.hub = hub
        self.reader = reader
        self.writer = writer
        peer = writer.get_extra_info("peername")
        self.peer = peer[0] if peer else "?"
        self.port = peer[1] if peer and len(peer) > 1 else 0

    def send(self, text: str) -> None:
        """Queue text to this client."""
        if not self.writer.is_closing():
            self.writer.write(text.encode())

    async def run(self) -> None:
        """Serve this client until it disconnects."""
        self.hub.clients.append(self)
        log(f"client {self.peer}:{self.port} connected ({len(self.hub.clients)} total)")
        self.send(self.hub.dump(self))
        await self.writer.drain()

        block: list[str] = []
        try:
            while True:
                raw = await self.reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if block:
                        self.handle(block)
                        block = []
                        await self.writer.drain()
                    continue
                block.append(line)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if self in self.hub.clients:
                self.hub.clients.remove(self)
            # Release every lock this client owned, like a real server does.
            self.release_locks()
            log(f"client {self.peer}:{self.port} gone ({len(self.hub.clients)} left)")
            with contextlib.suppress(OSError):
                self.writer.close()

    def release_locks(self) -> None:
        """Unlock everything this client held."""
        for (kind, index), owner in list(self.hub.lock_owner.items()):
            if owner != self.peer:
                continue
            del self.hub.lock_owner[(kind, index)]
            target = {
                "video": self.hub.locks,
                "monitor": self.hub.monitor_locks,
                "serial": self.hub.serial_locks,
            }[kind]
            if index < len(target):
                target[index] = LOCK_UNLOCKED
            name = {
                "video": "VIDEO OUTPUT LOCKS",
                "monitor": "MONITORING OUTPUT LOCKS",
                "serial": "SERIAL PORT LOCKS",
            }[kind]
            self.hub.push(name, {index: LOCK_UNLOCKED}, kind=kind)

    # -------------------------------------------------------------- requests

    def handle(self, block: list[str]) -> None:
        """Handle one request block from this client."""
        header = block[0].strip()
        body = block[1:]

        if header == "PING:":
            self.send("ACK\n\n")
            return

        if not header.endswith(":"):
            log(f"  NAK (no colon): {header!r}")
            self.send("NAK\n\n")
            return

        name = header[:-1].strip()

        if name in READ_ONLY:
            log(f"  {name}: hardware status from a client, ignored")
            self.send("ACK\n\n")
            return

        known = {"PROTOCOL PREAMBLE", "VIDEOHUB DEVICE", "VIDEO INPUT STATUS"}
        if self.hub.modern:
            known.add("CONFIGURATION")
        if name not in WRITABLE and name not in known:
            log(f"  NAK (unknown block): {name}")
            self.send("NAK\n\n")
            return

        # An empty body is a request to resend that block in full.
        if not body:
            self.send("ACK\n\n")
            self.resend(name)
            return

        if self.hub.present != "true":
            log(f"  NAK ({name}: no device attached)")
            self.send("NAK\n\n")
            return

        handlers = {
            "VIDEO OUTPUT ROUTING": lambda: self.set_routing(
                body,
                "VIDEO OUTPUT ROUTING",
                self.hub.routing,
                self.hub.locks,
                self.hub.inputs,
                "video",
            ),
            "VIDEO MONITORING OUTPUT ROUTING": lambda: self.set_routing(
                body,
                "VIDEO MONITORING OUTPUT ROUTING",
                self.hub.monitor_routing,
                self.hub.monitor_locks,
                self.hub.inputs,
                "monitor",
            ),
            "SERIAL PORT ROUTING": lambda: self.set_routing(
                body,
                "SERIAL PORT ROUTING",
                self.hub.serial_routing,
                self.hub.serial_locks,
                self.hub.serials,
                "serial",
            ),
            "VIDEO OUTPUT LOCKS": lambda: self.set_locks(
                body, "VIDEO OUTPUT LOCKS", self.hub.locks, "video"
            ),
            "MONITORING OUTPUT LOCKS": lambda: self.set_locks(
                body, "MONITORING OUTPUT LOCKS", self.hub.monitor_locks, "monitor"
            ),
            "SERIAL PORT LOCKS": lambda: self.set_locks(
                body, "SERIAL PORT LOCKS", self.hub.serial_locks, "serial"
            ),
            "INPUT LABELS": lambda: self.set_labels(body, "INPUT LABELS", self.hub.input_labels),
            "OUTPUT LABELS": lambda: self.set_labels(body, "OUTPUT LABELS", self.hub.output_labels),
            "MONITORING OUTPUT LABELS": lambda: self.set_labels(
                body, "MONITORING OUTPUT LABELS", self.hub.monitor_labels
            ),
            "SERIAL PORT LABELS": lambda: self.set_labels(
                body, "SERIAL PORT LABELS", self.hub.serial_labels
            ),
            "SERIAL PORT DIRECTIONS": lambda: self.set_directions(body),
            "CONFIGURATION": lambda: self.set_configuration(body),
        }

        handler = handlers.get(name)
        if handler is None:
            log(f"  NAK (not writable): {name}")
            self.send("NAK\n\n")
            return

        handler()

    def resend(self, name: str) -> None:
        """Resend one block in full."""
        hub = self.hub
        if name == "PROTOCOL PREAMBLE":
            self.send(hub.preamble())
        elif name == "VIDEOHUB DEVICE":
            self.send(hub.device_block())
        elif name == "INPUT LABELS":
            self.send(hub.indexed(name, hub.input_labels))
        elif name == "OUTPUT LABELS":
            self.send(hub.indexed(name, hub.output_labels))
        elif name == "MONITORING OUTPUT LABELS":
            self.send(hub.indexed(name, hub.monitor_labels))
        elif name == "SERIAL PORT LABELS":
            self.send(hub.indexed(name, hub.serial_labels))
        elif name == "VIDEO OUTPUT ROUTING":
            self.send(hub.indexed(name, hub.routing))
        elif name == "VIDEO MONITORING OUTPUT ROUTING":
            self.send(hub.indexed(name, hub.monitor_routing))
        elif name == "SERIAL PORT ROUTING":
            self.send(hub.indexed(name, hub.serial_routing))
        elif name == "VIDEO OUTPUT LOCKS":
            self.send(hub.indexed(name, hub.locks_for(self, "video", hub.locks)))
        elif name == "MONITORING OUTPUT LOCKS":
            self.send(hub.indexed(name, hub.locks_for(self, "monitor", hub.monitor_locks)))
        elif name == "SERIAL PORT LOCKS":
            self.send(hub.indexed(name, hub.locks_for(self, "serial", hub.serial_locks)))
        elif name == "SERIAL PORT DIRECTIONS":
            self.send(hub.indexed(name, hub.serial_dirs))
        elif name == "CONFIGURATION" and hub.modern:
            self.send(hub.configuration())
        elif name == "VIDEO INPUT STATUS" and hub.cards:
            self.send(hub.indexed(name, hub.input_status))
        log(f"  resent {name}")

    def set_routing(
        self,
        body: list[str],
        name: str,
        target: list[int],
        locks: list[str],
        source_count: int,
        kind: str,
    ) -> None:
        """Apply a routing request."""
        changes: dict[int, object] = {}
        for line in body:
            index_text, _, value_text = line.partition(" ")
            if not index_text.isdigit() or not value_text.strip().lstrip("-").isdigit():
                log(f"  NAK (bad routing line): {line!r}")
                self.send("NAK\n\n")
                return
            index = int(index_text)
            value = int(value_text.strip())
            if not 0 <= index < len(target) or not 0 <= value < source_count:
                log(f"  NAK (out of range): {line!r}")
                self.send("NAK\n\n")
                return
            if locks[index] != LOCK_UNLOCKED:
                owner = self.hub.lock_owner.get((kind, index))
                if owner != self.peer:
                    log(f"  ACK but refused: port {index} locked by {owner}")
                    self.send("ACK\n\n")
                    return
            if target[index] != value:
                changes[index] = value

        self.send("ACK\n\n")
        for index, value in changes.items():
            target[index] = int(value)
        if changes:
            log(f"  {name}: {changes}")
            self.hub.push(name, changes)

    def set_locks(self, body: list[str], name: str, target: list[str], kind: str) -> None:
        """Apply a lock request."""
        changes: dict[int, object] = {}
        for line in body:
            index_text, _, value_text = line.partition(" ")
            value = value_text.strip().upper()
            if not index_text.isdigit() or value not in {
                LOCK_OWNED,
                LOCK_UNLOCKED,
                LOCK_FORCE,
                LOCK_LOCKED,
            }:
                log(f"  NAK (bad lock line): {line!r}")
                self.send("NAK\n\n")
                return
            index = int(index_text)
            if not 0 <= index < len(target):
                log(f"  NAK (lock out of range): {line!r}")
                self.send("NAK\n\n")
                return

            owner = self.hub.lock_owner.get((kind, index))
            if value in {LOCK_OWNED, LOCK_LOCKED}:
                if target[index] != LOCK_UNLOCKED and owner != self.peer:
                    log(f"  ACK but refused: port {index} already locked by {owner}")
                    self.send("ACK\n\n")
                    return
                self.hub.lock_owner[(kind, index)] = self.peer
                target[index] = LOCK_OWNED
                changes[index] = LOCK_OWNED
            elif value == LOCK_UNLOCKED:
                if target[index] != LOCK_UNLOCKED and owner != self.peer:
                    log(f"  ACK but refused: cannot unlock {index}, owned by {owner}")
                    self.send("ACK\n\n")
                    return
                self.hub.lock_owner.pop((kind, index), None)
                target[index] = LOCK_UNLOCKED
                changes[index] = LOCK_UNLOCKED
            else:  # F, force
                self.hub.lock_owner.pop((kind, index), None)
                target[index] = LOCK_UNLOCKED
                changes[index] = LOCK_UNLOCKED

        self.send("ACK\n\n")
        if changes:
            log(f"  {name}: {changes}")
            self.hub.push(name, changes, kind=kind)

    def set_labels(self, body: list[str], name: str, target: list[str]) -> None:
        """Apply a label change."""
        changes: dict[int, object] = {}
        for line in body:
            index_text, _, label = line.partition(" ")
            if not index_text.isdigit():
                log(f"  NAK (bad label line): {line!r}")
                self.send("NAK\n\n")
                return
            index = int(index_text)
            if not 0 <= index < len(target):
                log(f"  NAK (label out of range): {line!r}")
                self.send("NAK\n\n")
                return
            if target[index] != label:
                changes[index] = label

        self.send("ACK\n\n")
        for index, label in changes.items():
            target[index] = str(label)
        if changes:
            log(f"  {name}: {changes}")
            self.hub.push(name, changes)

    def set_configuration(self, body: list[str]) -> None:
        """Apply a CONFIGURATION change (Take Mode, protocol 2.8)."""
        values = {}
        for line in body:
            key, separator, value = line.partition(":")
            if separator:
                values[key.strip()] = value.strip().lower()
        take_mode = values.get("Take Mode")
        if take_mode not in {"true", "false"}:
            log(f"  NAK (bad configuration): {body!r}")
            self.send("NAK\n\n")
            return
        self.send("ACK\n\n")
        new = take_mode == "true"
        if new != self.hub.take_mode:
            self.hub.take_mode = new
            log(f"  CONFIGURATION: Take Mode {take_mode}")
            for client in list(self.hub.clients):
                client.send(self.hub.configuration())

    def set_directions(self, body: list[str]) -> None:
        """Apply a serial port direction change."""
        changes: dict[int, object] = {}
        for line in body:
            index_text, _, value_text = line.partition(" ")
            value = value_text.strip().lower()
            if not index_text.isdigit() or value not in SERIAL_DIRECTIONS:
                log(f"  NAK (bad direction line): {line!r}")
                self.send("NAK\n\n")
                return
            index = int(index_text)
            if not 0 <= index < len(self.hub.serial_dirs):
                log(f"  NAK (direction out of range): {line!r}")
                self.send("NAK\n\n")
                return
            if self.hub.serial_dirs[index] != value:
                changes[index] = value

        self.send("ACK\n\n")
        for index, value in changes.items():
            self.hub.serial_dirs[index] = str(value)
        if changes:
            log(f"  SERIAL PORT DIRECTIONS: {changes}")
            self.hub.push("SERIAL PORT DIRECTIONS", changes)


def log(message: str) -> None:
    """Print a line and flush, so piping to a file stays readable."""
    print(message, flush=True)


async def churn(hub: Hub, interval: float) -> None:
    """Change a random route periodically, as another operator would."""
    while True:
        await asyncio.sleep(interval)
        if hub.present != "true" or not hub.outputs or not hub.inputs:
            continue
        output = random.randrange(hub.outputs)  # noqa: S311 - test tool, not crypto
        if hub.locks[output] != LOCK_UNLOCKED:
            continue
        source = random.randrange(hub.inputs)  # noqa: S311 - test tool, not crypto
        if hub.routing[output] == source:
            continue
        hub.routing[output] = source
        log(f"churn: output {output + 1} <- input {source + 1}")
        hub.push("VIDEO OUTPUT ROUTING", {output: source})


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(
        description="Blackmagic Videohub protocol simulator (v2.3).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on")  # noqa: S104
    parser.add_argument("--port", type=int, default=9990, help="port to listen on")
    parser.add_argument("--model", default="Blackmagic Smart Videohub 20 x 20")
    parser.add_argument(
        "--protocol",
        default="2.8",
        choices=PROTOCOL_VERSIONS,
        help="2.8 behaves like current firmware, 2.3 like the published document",
    )
    parser.add_argument(
        "--unique-id",
        default="7C2E0D0000AA",
        help="unique id reported with protocol 2.8 (a made-up MAC address)",
    )
    parser.add_argument(
        "--friendly-name",
        default=None,
        help="friendly name reported with protocol 2.8 (default: the model)",
    )
    parser.add_argument("--inputs", type=int, default=20)
    parser.add_argument("--outputs", type=int, default=20)
    parser.add_argument("--monitoring-outputs", type=int, default=0)
    parser.add_argument("--serial-ports", type=int, default=0)
    parser.add_argument(
        "--device-present",
        default="true",
        choices=["true", "false", "needs_update"],
        help="what the server reports about the attached chassis",
    )
    parser.add_argument("--input-label", default="CAM {n}", help="template, {n} = port number")
    parser.add_argument("--output-label", default="OUT {n}", help="template, {n} = port number")
    parser.add_argument(
        "--duplicate-labels",
        action="store_true",
        help="give two inputs the same label, and one a colon in it",
    )
    parser.add_argument(
        "--cards",
        action="store_true",
        help="report hardware status blocks, as a Universal Videohub does",
    )
    parser.add_argument("--missing-inputs", type=int, default=0, help="inputs without a card")
    parser.add_argument("--missing-outputs", type=int, default=0, help="outputs without a card")
    parser.add_argument("--optical-inputs", type=int, default=0, help="inputs reported as Optical")
    parser.add_argument(
        "--foreign-lock",
        type=int,
        default=None,
        metavar="OUTPUT",
        help="0-based output locked by another client, to test force unlock",
    )
    parser.add_argument(
        "--churn",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="change a random route every so often (0 = never)",
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    """Run the simulator."""
    args = parse_args(argv)
    if args.inputs < 1 or args.outputs < 1:
        log("inputs and outputs must both be at least 1")
        return 2

    hub = Hub(args)
    server = await asyncio.start_server(lambda r, w: Client(hub, r, w).run(), args.host, args.port)
    where = ", ".join(str(s.getsockname()) for s in server.sockets or [])
    log(f"Videohub simulator (protocol {hub.protocol}) listening on {where}")
    log(f"  {hub.model}: {hub.inputs} in x {hub.outputs} out, device present: {hub.present}")
    if hub.cards:
        missing = sum(1 for s in hub.input_status if s == "None")
        log(f"  hardware status on, {missing} input port(s) without a card")
    if args.churn:
        log(f"  changing a random route every {args.churn:g}s")
    log("  Ctrl-C to stop")

    tasks = []
    if args.churn:
        tasks.append(asyncio.create_task(churn(hub, args.churn)))
    try:
        async with server:
            await server.serve_forever()
    except asyncio.CancelledError:
        pass
    finally:
        for task in tasks:
            task.cancel()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        log("\nstopped")
