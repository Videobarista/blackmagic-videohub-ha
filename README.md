# Blackmagic Videohub for Home Assistant

Local push integration for Blackmagic Design Videohub SDI routers, using the
Videohub Ethernet Protocol v2.3 (TCP port 9990).

Works with any chassis size (12x12, 20x20, 40x40, 64x64 …) and with both the
built-in Videohub Server and Videohub Server running on a computer.

## Why push

The Videohub Server sends a status update to **every** connected client when a
route, label or lock changes. This integration keeps one persistent TCP
connection open and never polls, so crosspoints changed by other control
software, a Smart Control panel or the front panel show up in Home Assistant
straight away.

## Entities

| Entity | Description |
| --- | --- |
| `select` per video output | Named after the output label. Options are all video inputs, formatted as `18: CAM 3`, so duplicate labels stay distinguishable. |
| `switch` per video output | Output lock. Off = unlocked; the integration never locks by itself. |
| `binary_sensor` Connection | TCP connection state, stays available while offline. |
| `sensor` diagnostics | IP address, device status, model, protocol version, input and output count. |

Locked outputs refuse route changes until the lock is released. A lock held by
another client (`L`) can only be removed with the force unlock action.

## Actions

`blackmagic_videohub.route` — target an output `select` and pass an input as a
1-based port number or an exact input label:

```yaml
action: blackmagic_videohub.route
target:
  entity_id: select.videohub_pgm
data:
  input: "18"
```

`blackmagic_videohub.force_unlock` — target a lock `switch` to override a lock
held by another client.

Salvos are just Home Assistant scenes: capture a set of output selects and
recall them in one go.

## Installation

HACS → three dots → Custom repositories → add this repository URL with
category **Integration** → install → restart Home Assistant → Settings →
Devices & services → Add integration → Blackmagic Videohub.

## Notes and limitations

- The protocol exposes no serial number, so the config entry is keyed on the
  host address. Give the Videohub a fixed DHCP lease.
- Videohubs have no power control over Ethernet; there is no on/off switch.
- Version 0.1.0 covers video outputs only. Monitoring outputs, serial port
  routing, processing units and frame buffers are parsed as unknown blocks and
  ignored.
- Labels are read-only in Home Assistant.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 HuisAutomatisering.

Blackmagic Design, Videohub and Smart Videohub are trademarks of Blackmagic
Design Pty Ltd. This project is an independent community integration and is
not affiliated with or endorsed by Blackmagic Design.
