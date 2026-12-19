# Changelog

All notable changes to this project are documented here.
This project follows [Semantic Versioning](https://semver.org/).

## [0.2.1] - 2026-12-19

### Fixed
- The reconnect loop could outlive the integration after an unload or a failed
  setup, and kept dialling the Videohub. Stopping now waits for it to finish.
- Every reconnect left the previous connection's keepalive running for up to
  15 seconds. It is now stopped before a new connection starts.
- The test workflow could not install its dependencies: the pinned test
  harness requires Python 3.14.

### Changed
- Tests and Ruff run on Python 3.14, against a current Home Assistant release.
- GitHub Actions are pinned to verified commits: checkout v7.0.1, setup-python
  v7.1.0 and codeql-action v4.39.7. The previous version comments did not match
  the pinned commits.
- The manifest lists the integration under Media & entertainment.

## [0.2.0] - 2026-12-10

### Added
- Monitor-only option: follow a Videohub without ever changing it.
- Per-port card detection on Universal Videohubs. Ports reported as having no
  card fitted are left out of the entity set and the dropdowns.
- Option to hide inputs that still carry their factory label, for large
  routers where only some inputs are patched.
- Option to turn off the per-output lock switches, halving the entity count on
  a large chassis.
- Routing sensor carrying the whole crosspoint map as attributes.
- Device message sensor, so what the device reports stays out of the Home
  Assistant log.
- `refresh` action, asking the Videohub to resend its labels, routing and locks.
- Reconfigure flow, for changing the address without losing entities.
- The chassis layout is cached, so a Videohub that is switched off comes back
  as unavailable instead of failing to set up.
- `tools/videohub_sim.py`, a Videohub Server simulator for testing without
  hardware, including duplicate labels, missing cards and foreign locks.
- Tests, Ruff, hassfest, HACS and CodeQL workflows; alignment with the Home
  Assistant quality scale, Bronze tier.

### Changed
- Entity names carry a zero-padded port number, so a 64-output rack sorts
  correctly.
- Data from the device is treated as untrusted: port counts, label lengths,
  line lengths and block sizes are capped, and a parse failure is logged once
  rather than on every packet.
- Going offline is logged once, with one more line when the hub returns.
- The initial dump is considered complete only once the lock block has
  arrived, so locks are known before entities are created.
- Repository moved to the Videobarista organization.

### Fixed
- An assertion and a silently swallowed exception in the connection handling.
- The host field accepted any text; it now takes only an IP address or a
  hostname.

## [0.1.0] - 2026-12-09

### Added
- First version: one select per video output, lock switches, force unlock,
  diagnostic sensors, and a persistent push connection.
