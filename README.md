# Blackmagic Videohub for Home Assistant

⭐ **Using or liking this integration? Give it a star on [GitHub](https://github.com/Videobarista/blackmagic-videohub-ha)**, it helps others find it.

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Ruff workflow](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hassfest.yml)
[![Marketplace validation](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/codeql.yml)
[![Local only](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fblackmagic-videohub-ha%2Fmain%2Fcustom_components%2Fblackmagic_videohub%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![Quality scale: Gold (aligned)](https://img.shields.io/badge/quality%20scale-Gold%20(aligned)-ffd700.svg)](#quality-scale)
[![Tests](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-videohub-ha/actions/workflows/tests.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Videobarista/blackmagic-videohub-ha/badge)](https://scorecard.dev/viewer/?uri=github.com/Videobarista/blackmagic-videohub-ha)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Videobarista/blackmagic-videohub-ha?sort=semver)](https://github.com/Videobarista/blackmagic-videohub-ha/releases)

<!-- ha-marketplace:exclude-start -->
[![Open this repository in the Home Assistant Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=blackmagic-videohub-ha&category=integration)
<!-- ha-marketplace:exclude-end -->

Control a Blackmagic Design Videohub SDI router from Home Assistant, over the
Videohub Ethernet Protocol (TCP port 9990), as published in v2.3 and as current
firmware speaks it (protocol 2.8).

Every video output becomes a dropdown that picks its input. That is the only
direction a router works in: an input can feed many outputs, but an output has
exactly one source.

## Use cases

- **One-touch salvos.** Save a scene with the routes for "rehearsal", "show"
  or "break", and recall the whole matrix with one tap or one automation.
- **Follow the show.** Switch the projector feed when a playlist starts, or put
  the stage camera on the foyer screens when the doors open.
- **Watch without touching.** With monitor only on, see on a dashboard what
  another control system routes, with no way to change it by accident.
- **Protect a feed.** Lock the programme output during a live event, so
  nobody reroutes it from another panel until the lock is released.
- **Keep an eye on the rack.** Get told when the router goes offline, or when
  it needs a firmware update before it can be controlled.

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

**ATEM switchers:** most do not speak this protocol (an ATEM Mini Extreme has
port 9990 closed). Larger models with a built-in router, such as the ATEM
Constellation, announce that router as a Videohub; Home Assistant offers it,
marked as built in, and it can be added like a Videohub. This has not been
tested on an ATEM. The switcher itself needs its own integration.

## Supported functions

| Entity | What it does |
| --- | --- |
| `select` per video output | The output is the entity; the dropdown picks the input. Named after the label on the Videohub with a padded number, `01 PGM`, so a 64-output rack sorts correctly. Options read `18: CAM 3`, so duplicate labels stay distinguishable. |
| `switch` per video output | The output's lock. Off is unlocked, and the integration never locks anything by itself. |
| `sensor` Routing | The whole crosspoint map in one entity, as attributes. Handy for dashboard cards and templates. |
| `sensor` Device status | Ready, no chassis attached, or firmware update needed. |
| `sensor` Device message | What the device itself reported, such as a rejected request, so it does not end up in your Home Assistant log. |
| `binary_sensor` Connection | Whether the connection is up. Stays available while the Videohub is off. |
| `sensor` IP address | The address the integration talks to. |
| `sensor` Model, Protocol version, Video inputs, Video outputs | Disabled by default; the same facts are on the device page. |

When a Videohub needs a firmware update before it accepts Ethernet control,
Home Assistant shows a repair notice under **Settings** → **System** →
**Repairs**. It disappears by itself once the Videohub is ready.

### Locks

A locked output refuses route changes until the lock is released, whoever set
it. Turning the lock switch off releases a lock Home Assistant holds itself; a
lock held by another client needs the force unlock action. While the Videohub
has not reported a lock yet, the lock switch is unavailable rather than
guessing "unlocked".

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

None of these is limited to administrators: routing and releasing a lock are
everyday operation of a router. A label that two inputs share is refused
rather than guessed; use the port number then.

## Examples

A salvo as a scene, recalled from a dashboard button or an automation:

```yaml
scene:
  - name: Show
    entities:
      select.videohub_01_pgm: "03: CAM 3"
      select.videohub_02_monitor_wall: "05: Playout"
      select.videohub_03_recorder: "03: CAM 3"
```

Put the stage camera on the foyer screens when the doors open:

```yaml
automation:
  - alias: Doors open, stage on the foyer screens
    triggers:
      - trigger: state
        entity_id: input_boolean.doors_open
        to: "on"
    actions:
      - action: blackmagic_videohub.route
        target:
          entity_id: select.videohub_04_foyer
        data:
          input: "Stage camera"
```

Lock the programme output while a show is on air:

```yaml
automation:
  - alias: Lock programme during the show
    triggers:
      - trigger: state
        entity_id: input_boolean.on_air
    actions:
      - action: >-
          switch.turn_{{ 'on' if trigger.to_state.state == 'on' else 'off' }}
        target:
          entity_id: switch.videohub_01_pgm_lock
```

Get a notification when the router drops off the network:

```yaml
automation:
  - alias: Videohub offline
    triggers:
      - trigger: state
        entity_id: binary_sensor.videohub_connection
        to: "off"
        for: "00:01:00"
    actions:
      - action: notify.notify
        data:
          message: The Videohub has been unreachable for a minute.
```

## Installation

Requires Home Assistant 2025.11 or newer.

<!-- ha-marketplace:exclude-start -->
Add it to the Home Assistant Marketplace as a custom repository: **Settings**
→ **Marketplace** → **Add from link**, enter
`Videobarista/blackmagic-videohub-ha` and select **Add**. Install it from
there and restart Home Assistant. On Home Assistant versions before 2026.11,
HACS does the same under **Custom repositories**, category **Integration**.
<!-- ha-marketplace:exclude-end -->

On the same network, a Videohub announces itself and Home Assistant offers it
under **Settings** → **Devices & services** as discovered; confirm to add it.
Otherwise use **Add integration** → **Blackmagic Videohub** and enter its
address.

## Configuration

The setup form asks for:

- **Host** — the IP address or hostname of the Videohub, or of the computer
  running Videohub Server.
- **Port** — the Videohub Ethernet Protocol port, 9990. Only change it if you
  forward the protocol on another port.

The address can be changed later with **Reconfigure**, without losing
entities, history or automations. A different Videohub answering at the new
address is refused.

## Options

**Settings** → **Devices & services**, then **Configure** on the Videohub:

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

## Removal

Delete the integration from **Settings** → **Devices & services**. The cached
chassis layout and any repair notice are removed with it. Then remove it in the
Marketplace.

## Data updates

The integration opens one TCP connection and keeps it open. Every change is
pushed by the Videohub Server; nothing is polled. A no-op `PING` every 15
seconds notices a socket that died quietly, and a dropped connection is
retried with a backoff from 2 up to 60 seconds. Going offline and coming back
are each logged once, not on every attempt.

A route is never applied optimistically. The integration sends the request,
waits for the acknowledgement, and updates its state only when the Videohub
echoes the change back. The protocol documentation is explicit that a request
may be answered with something different if another client changed the same
port at the same time.

The chassis layout (ports and labels) is kept between restarts, so a Videohub
that is switched off still shows its outputs, as unavailable, and comes back
by itself. When an output label is changed on the Videohub, its entities are
renamed ten seconds after the last change.

## Discovery

Home Assistant listens for two announcements on the local network:

- `_blackmagic._tcp` with class `Videohub`, as Blackmagic devices announce
  themselves, carrying the Videohub's unique id;
- `_videohub._tcp`, which routers built into other products announce.

A discovered Videohub is identified by its unique id, so when it gets a new IP
address the existing entry follows it instead of a second one appearing. A
Videohub added by hand is linked to its unique id the first time it is
discovered at its address. If a Videohub is not discovered (another network
segment, a firewall, or Videohub Server on a computer), add it by address.

## Quality scale

**Quality scale: Gold (aligned).** The integration follows the Bronze, Silver
and Gold rules of the Home Assistant integration quality scale. Home Assistant
only grades integrations that live in core, so this is an alignment, not an
awarded tier. The status of every rule, with the reason for each exemption, is
in [`quality_scale.yaml`](custom_components/blackmagic_videohub/quality_scale.yaml).

## Local only

The integration talks to the Videohub on your own network and to nothing
else: no cloud service, no account, no telemetry, and no external Python
packages, because the protocol client ships with the integration. Discovery
uses Home Assistant's own local network announcements.

That is checked on every change, not just promised. The
[Local only workflow](.github/workflows/local-only.yml) runs
[`scripts/check_local_only.py`](scripts/check_local_only.py), which fails the
build if the integration's manifest declares a cloud class or extra
requirements, if any code opens a listener, webhook or HTTP client, if a
connection is opened outside the protocol client, or if an internet address is
hard-coded anywhere. The tests then confirm at runtime that the only
connection goes to the address you configured.

## Known limitations

- **Not yet verified on physical hardware.** Everything is tested against a
  protocol simulator modelled on both the published document and a capture of
  a real unit. Discovery follows the announcement other Blackmagic devices
  make and a Videohub library documents, not one captured from a Videohub. See
  [docs/hardware-test.md](docs/hardware-test.md).
- **Video outputs only.** Monitoring outputs, serial port routing, processing
  units and frame buffers are parsed and then ignored.
- **Labels are read-only** in Home Assistant. Change them in Videohub Setup.
- **Identity.** Current firmware (protocol 2.8) reports a unique id, and the
  integration keys on it. Older firmware reports none; there the address is
  the identity, so give the Videohub a fixed DHCP lease.
- **No power control.** Videohubs have none over Ethernet, so a switched-off
  Videohub shows as unavailable rather than off.
- **IPv4 only** for discovery; a Videohub can still be added by hostname.
- The protocol has **no authentication and no encryption**. Anyone on the same
  network can route your signals; that is a property of the device, not of
  this integration.

## Troubleshooting

**Everything is unavailable.** Check the Connection sensor. If it is off, the
Videohub or its server is unreachable; the integration keeps retrying on its
own and recovers without a restart.

**"Connected to the Videohub Server, but no Videohub chassis is attached."**
The server answered but reports no device. On a Videohub Server computer,
check the USB or Thunderbolt connection to the chassis.

**A repair notice says the firmware needs an update.** Update the Videohub
with Blackmagic Videohub Setup; the notice clears itself afterwards.

**A route does nothing.** Check whether the output is locked, by that output's
lock switch or the `locked_by` attribute. Locked outputs refuse changes by
design. The Device message sensor shows when the Videohub rejected a request.

**A Videohub is not discovered.** Discovery only works on the same network
segment as Home Assistant. Add it by address instead.

**It will not connect at all.** Confirm port 9990 is open on the hub.

For a bug report, enable debug logging and include it, together with the
diagnostics download from the device page (it leaves out the address and the
unique id):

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
