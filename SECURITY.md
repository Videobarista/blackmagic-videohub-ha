# Security Policy

## Supported versions

The most recent release is the only supported version.

| Version | Supported |
| ------- | --------- |
| latest  | yes       |
| older   | no        |

## Reporting a vulnerability

Please report security issues privately through
[GitHub Security Advisories](https://github.com/Videobarista/blackmagic-videohub-ha/security/advisories/new)
rather than in a public issue.

Expect an acknowledgement within a few days. Because this is a hobby project
maintained in spare time, a fix may take longer; the advisory will be kept up
to date in the meantime.

## Scope

This integration speaks the Blackmagic Videohub Ethernet Protocol over a plain
TCP connection on the local network. The protocol has no authentication and no
transport encryption, and that cannot be fixed from this side: any device on
the same network can read and change the routing of a Videohub. Keep Videohubs
on a trusted or separate network.

In scope for a report:

- data from the device crashing, hanging or growing the memory of Home Assistant
- user input reaching the device unvalidated
- secrets, addresses or identifiers leaking into logs or diagnostics
- the integration overloading a device or the network

Out of scope:

- the absence of authentication or encryption in the protocol itself
- anything that requires access to the local network to begin with
