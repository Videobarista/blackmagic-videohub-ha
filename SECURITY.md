# Security Policy

## Supported versions

The most recent release is the only supported version.

| Version | Supported |
| ------- | --------- |
| latest  | yes       |
| older   | no        |

## Reporting a vulnerability

Please report security vulnerabilities privately through
[GitHub Security Advisories](https://github.com/Videobarista/blackmagic-videohub-ha/security/advisories/new)
rather than in a public issue. Include the integration version, what you did,
and what happened.

This is a hobby project maintained in spare time. What you can expect:

- an acknowledgement of your report within 7 days;
- a first assessment of the vulnerability within 30 days;
- updates in the advisory while a fix is being worked on.

## Disclosure policy

Vulnerabilities are handled through coordinated disclosure. The advisory is
published once a fixed release is out, and no later than 90 days after the
report, unless we agree on another date. Reporters are credited in the
advisory, unless they prefer not to be.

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
