# Blackmagic Videohub for Home Assistant

[![Version](https://img.shields.io/github/v/release/Videobarista/blackmagic-videohub-ha?label=version)](https://github.com/Videobarista/blackmagic-videohub-ha/releases)
[![Ruff](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/codeql.yml)
[![Tests](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/tests.yml)
[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://docs.astral.sh/ruff/)
[![Local only](https://img.shields.io/badge/local-only-success)](#local-only)
[![IoT class](https://img.shields.io/badge/IoT%20class-local%20push-success)](https://developers.home-assistant.io/docs/creating_integration_manifest#iot-class)
[![Quality scale](https://img.shields.io/badge/quality%20scale-bronze%20aligned-cd7f32)](#quality-scale)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=blackmagic-videohub-ha&category=integration)

Control a Blackmagic Design Videohub SDI router from Home Assistant, over the
Videohub Ethernet Protocol v2.3 (TCP port 9990).

Every video output becomes a dropdown that picks its input. That is the only
direction a router works in: an input can feed many outputs, but an output has
exactly one source.

## Why there is no polling

The Videohub Server pushes a status update to **every** connected client the
moment a route, label or lock changes. This integration holds one connection
open and listens. A crosspoint changed by your own control software, a Smart
Control panel or the front panel appears in Home Assistant right away, and
Home Assistant never fights another client for the device.

## Supported devices

Any Videohub reachable over the Videohub Ethernet Protocol, of any size, with
either the built-in Videohub Server or Videohub Server running on a computer:

- Smart Videohub, Smart Videohub CleanSwitch, Smart Videohub 12G
- Universal Videohub (up to 288x288), including per-port card detection
- Videohub 12G, Compact Videohub, Micro Videohub
- Blackmagic Videohub Server software on macOS or Windows

An **ATEM switcher is not a Videohub**: it has a routing matrix, but it does
not speak this protocol and does not listen on port 9990. Use an ATEM
integration for those.

## Entities

| Entity | What it does |
| --- | --- |
| `select` per video output | The output is the entity; the dropdown picks the input. Named `01 PGM`, so a 64-output rack sorts correctly. Options read `18: CAM 3`, so duplicate labels stay distinguishable. |
| `switch` per video output | The output's lock. Off is unlocked, and the integration never locks anything by itself. |
| `sensor` Routing | The whole crosspoint map in one entity, as attributes. Handy for dashboard cards and templates. |
| `sensor` Device message | What the device itself reported, such as a rejected request or firmware that needs updating, so it does not end up in your Home Assistant log. |
| `binary_sensor` Connection | Whether the connection is up. Stays available while the Videohub is off. |
| `sensor` diagnostics | IP address, device status, model, protocol version, input and output count. |

### Locks

A locked output refuses route changes until the lock is released. Turning the
lock switch off releases a lock Home Assistant holds itself; a lock held by
another client needs the force unlock action.

One thing worth knowing: **the protocol tracks lock ownership by IP address,
not by connection.** If your own control software runs on the same machine as
Home Assistant, the Videohub reports its locks as Home Assistant's own, and
Home Assistant can release them without forcing. Run them on different hosts
if you want that separation.

## Actions

`blackmagic_videohub.route` — target an output `select` and give an input as a
1-based port number or an exact input label:

```yaml
action: blackmagic_videohub.route
target:
  entity_id: select.videohub_01_pgm
data:
  input: "18"
```

`blackmagic_videohub.force_unlock` — target a lock `switch` to override a lock
held by another client.

`blackmagic_videohub.refresh` — target any output `select` to ask the Videohub
to resend its labels, routing and locks.

Salvos are simply Home Assistant scenes: capture a set of output selects and
recall them in one go.

## Options

Settings, devices and services, then **Configure** on the Videohub:

- **Monitor only** — follow the Videohub without ever changing it. Routing and
  locks become read-only and no lock switches are created. Useful on a router
  that another system owns.
- **Create a lock switch per output** — on by default. Turn it off on a large
  chassis to halve the entity count; the lock stays visible as an attribute of
  each output.
- **Hide inputs that still have their default label** — keeps the dropdown
  short on a big router where only some inputs are patched. The input an
  output is currently watching is always listed, so the state is never hidden.

On a Universal Videohub, ports with no card fitted are left out automatically.
That comes from the device, not from a guess about the label.

## Installation

HACS, then the three-dot menu, **Custom repositories**, paste this
repository's URL and pick category **Integration**. Install, restart Home
Assistant, then **Settings** → **Devices & services** → **Add integration** →
**Blackmagic Videohub**, and enter the address.

## Removal

Delete the integration from **Settings** → **Devices & services**. The cached
chassis layout is removed with it. Then uninstall it in HACS.

## Testing without hardware

`tools/videohub_sim.py` is a Videohub Server simulator. It serves the real
protocol, so Home Assistant can add it like a real device: a full dump on
connect, updates pushed to every client, ACK and NAK, and locks owned per
client address.

```bash
# A 20x20 on the default port
python3 tools/videohub_sim.py

# A 64x64 Universal Videohub with eight empty input slots
python3 tools/videohub_sim.py --inputs 64 --outputs 64 --cards --missing-inputs 8

# Change a route every ten seconds, as if another operator were at work
python3 tools/videohub_sim.py --churn 10

# A server with no chassis attached
python3 tools/videohub_sim.py --device-present false
```

`--duplicate-labels` and `--foreign-lock 3` cover the two cases that are
awkward to produce on real hardware: two inputs with the same name, and a port
locked by somebody else. Run `--help` for the rest. It writes nothing to disk.

## Data updates

The integration opens one TCP connection and keeps it open. Every change is
pushed by the Videohub Server; nothing is polled. A no-op `PING` every 15
seconds notices a socket that died quietly, and a dropped connection is
retried with a backoff from 2 up to 60 seconds. Going offline is logged once,
not on every attempt.

A route is never applied optimistically. The integration sends the request,
waits for the acknowledgement, and updates its state only when the Videohub
echoes the change back. The protocol documentation is explicit that a request
may be answered with something different if another client changed the same
port at the same time.

## Quality scale

This integration is written to align with the Home Assistant quality scale,
Bronze tier. Home Assistant only grades integrations that live in core, so
this is an alignment rather than an awarded tier.

## Local only

The integration talks to the Videohub on your own network and to nothing else.
No cloud service, no account, no telemetry, and no external Python packages:
the protocol client ships with the integration.

## Known limitations

- **Video outputs only.** Monitoring outputs, serial port routing, processing
  units and frame buffers are parsed and then ignored.
- **Labels are read-only** in Home Assistant. Change them in Videohub Setup.
- **No discovery.** The published protocol documents no discovery mechanism,
  so there is no service type to filter on without guessing. Add the hub by
  address.
- **No serial number exists in the protocol**, so a config entry is keyed on
  the address. Give the Videohub a fixed DHCP lease. The address can be
  changed later with Reconfigure, without losing your entities.
- **No power control.** Videohubs have none over Ethernet.
- The protocol has **no authentication and no encryption**. Anyone on the same
  network can route your signals; that is a property of the device, not of
  this integration.

## Troubleshooting

**Everything is unavailable.** Check the Connection sensor. If it is off, the
Videohub or its server is unreachable; the integration keeps retrying on its
own and recovers without a restart.

**"Connected to the Videohub Server, but no Videohub chassis is attached."**
The server answered but reports no device. On a Videohub Server computer,
check the USB or Thunderbolt connection to the chassis. The Device message
sensor also says when firmware is too old for Ethernet control.

**A route does nothing.** Check whether the output is locked, by that output's
lock switch or the `locked_by` attribute. Locked outputs refuse changes by
design.

**It will not connect at all.** Confirm port 9990 is open on the hub. Note
that an ATEM does not serve this protocol.

For a bug report, enable debug logging and include it:

```yaml
logger:
  default: warning
  logs:
    custom_components.blackmagic_videohub: debug
```

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Videobarista.

Blackmagic Design, Videohub, Smart Videohub and Universal Videohub are
trademarks of Blackmagic Design Pty Ltd. This is an independent community
integration, not affiliated with or endorsed by Blackmagic Design.
