# Changelog

All notable changes to this project are documented here.
This project follows [Semantic Versioning](https://semver.org/).

## [0.4.2] - 2026-12-30

### Fixed
- Texts that the setup and reconfigure forms share are written once, as
  references, so the latest hassfest passes without warnings. What you see in
  Home Assistant is unchanged.

## [0.4.1] - 2026-12-30

### Changed
- The status badges show in the Home Assistant Marketplace again; only the
  GitHub installation steps are hidden there.
- The README asks for a star on GitHub.
- Installation and removal refer to the Home Assistant Marketplace instead of
  HACS.
- The security policy states response times and the disclosure policy.

## [0.4.0] - 2026-12-30

Aligned with the Home Assistant quality scale, Gold tier.

### Added
- Discovery: Home Assistant finds Videohubs on the network (`_blackmagic._tcp`
  with class Videohub, and `_videohub._tcp`) and follows a Videohub to a new
  IP address by its unique id. Routers built into another product, such as an
  ATEM Constellation, are offered with an explanation of what they are.
- A repair notice while the Videohub needs a firmware update before it
  accepts Ethernet control.
- Device status and device message are translated states.
- Entity, error and notification texts are translated (English and Dutch);
  icons come from `icons.json`.
- Model, protocol version and port count sensors are disabled by default.
- README sections for use cases, examples, configuration and discovery.

### Changed
- Entities are renamed when an output label changes on the Videohub, ten
  seconds after the last change.
- A lock the Videohub has not reported is shown as unknown, never as unlocked.
- The actions are registered when the integration loads, so they exist even
  while no Videohub is set up.
- Tests run against Home Assistant 2026.12 with its own test package, and
  fail below 95 % coverage.
- The hassfest and HACS workflows fail on warnings as well as errors.
- The manifest declares how the integration connects (local network).
- Parts of the README meant only for GitHub are left out of the Marketplace.
- Dependabot groups its updates into one pull request a month per ecosystem.
- Requires Home Assistant 2025.11 or newer.

### Fixed
- Starting while the Videohub was unreachable logged that twice.
- After a failed first connection the reconnect loop never retried on its own.
- `quality_scale.yaml` claimed the actions were registered in `async_setup`
  when they were not.

## [0.3.1] - 2026-12-19

### Changed
- The README is written for people who own a Videohub. Notes for working on
  the integration itself, including the simulator, moved to
  `docs/development.md`.

## [0.3.0] - 2026-12-19

Checked against a capture of a real Smart Videohub CleanSwitch running
protocol 2.8, which behaves differently from the published v2.3 document.

### Added
- The Videohub's own unique id (protocol 2.8) is used as its identity, so a
  changed IP address is recognised as the same hub. Existing entries switch
  to it automatically the next time they connect.
- The friendly name set on the Videohub names the device when it is added.
- Take Mode from the CONFIGURATION block, as an attribute of the Routing
  sensor and in diagnostics.
- Reconfigure refuses an address where a different Videohub answers.
- The simulator speaks protocol 2.8 by default, like current firmware, and
  `--protocol 2.3` for the published behaviour.
- `docs/hardware-test.md`, a checklist for the first test on a real unit.
- Local only check, OpenSSF Scorecard, and a release workflow that attaches a
  zip with signed build provenance to every release.
- Dependabot also keeps the test and lint tools up to date.

### Fixed
- The initial state was considered complete as soon as the locks arrived. On
  2.8 firmware the locks come before the routing, so entities could start
  without knowing their input. The integration now waits for both, or for
  the END PRELUDE marker.
- Reconfigure refused every new address for a hub keyed on its address.

### Changed
- Ruff runs at a pinned version; every checkout runs without stored
  credentials; the HACS and hassfest actions are pinned to a commit.
- Diagnostics leave out the unique id.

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
