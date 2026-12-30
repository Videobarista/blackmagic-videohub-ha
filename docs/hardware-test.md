# Testing on a real Videohub

Everything in this integration has been tested against the bundled simulator
(see [development.md](development.md)),
which follows both the published protocol document (v2.3) and a capture of a
real Smart Videohub CleanSwitch running protocol 2.8. This checklist is for
the first session on real hardware: it confirms what the simulator cannot,
and collects what is still missing for automatic discovery.

Use a Mac or Linux computer on the same network as the Videohub. Note the
Videohub's model and firmware version (Blackmagic Videohub Setup shows both).

## 1. Capture what the Videohub says

These two captures settle the open questions in one go. Keep the output; it
is what a follow-up fix is built from.

**The protocol dump.** In Terminal, replace the address and let it run for a
few seconds, then press Ctrl-C:

```bash
nc 192.0.2.10 9990 | tee videohub-dump.txt
```

Look for: the `Version:` line, a `Unique ID:` and `Friendly name:` in the
`VIDEOHUB DEVICE` block, the order of the blocks, and whether the dump ends
with `END PRELUDE:`.

**The network announcement.** The integration already listens for
`_blackmagic._tcp` with class `Videohub` (and for `_videohub._tcp`), based on
what other Blackmagic devices announce. Confirm that on the real unit. On a
Mac:

```bash
dns-sd -B _blackmagic._tcp
```

Wait until the Videohub appears, note its instance name, press Ctrl-C, then:

```bash
dns-sd -L "<instance name>" _blackmagic._tcp
```

Look for `class=Videohub` and the `unique id` in the TXT record. Also run
`dns-sd -B _videohub._tcp` to see whether it announces that service too. On
Linux, `avahi-browse -rt _blackmagic._tcp` shows the same.

## 2. Add it to Home Assistant

Turn on debug logging first:

```yaml
logger:
  default: warning
  logs:
    custom_components.blackmagic_videohub: debug
```

- [ ] The Videohub appears under Settings → Devices & services as
      discovered, once, named after its friendly name; confirming adds it.
- [ ] Adding by address works too (on another Home Assistant, or after
      deleting the discovered one), and the device is named after the
      Videohub's friendly name (or model, on older firmware).
- [ ] There is one output select per video output, numbered `01`, `02` …
- [ ] Each dropdown lists the inputs as `01: label`, and shows the current
      route straight after setup, without waiting.
- [ ] The Routing sensor shows the whole crosspoint map.

## 3. Routing and push

- [ ] Picking an input in Home Assistant switches the Videohub.
- [ ] A route changed in Videohub Control, on a Smart Control panel or on the
      front panel appears in Home Assistant within a second.
- [ ] The `blackmagic_videohub.route` action works with a port number and with
      an exact label.

## 4. Locks

Run Videohub Control on a **different computer** from Home Assistant: lock
ownership is tracked per IP address, so two clients on one machine count as
the same owner.

- [ ] Turning a lock switch on locks the output; routing it from Home
      Assistant is then refused with a clear message.
- [ ] Turning the lock off releases it and routing works again.
- [ ] A lock set in Videohub Control shows as `locked_by: other_client`, and
      turning the switch off is refused.
- [ ] `blackmagic_videohub.force_unlock` releases that lock.

## 5. Outages

- [ ] Pull the Videohub's network cable for a minute: everything goes
      unavailable, the log shows one line, and it recovers by itself with one
      more line when the cable is back.
- [ ] Restart Home Assistant with the Videohub switched off: the entities are
      there and unavailable, not "Failed to set up", and come back when the
      Videohub is switched on.
- [ ] Change the Videohub's IP address: with discovery the existing device
      follows it by itself; adding it again by hand or Reconfigure also
      updates it instead of making a second one.
- [ ] Change an output label in Videohub Setup: about ten seconds later the
      entity in Home Assistant carries the new name.

## 6. Options

- [ ] Monitor only: routing and locks can no longer be changed from Home
      Assistant, and no lock switches exist.
- [ ] Turning lock switches off removes them; the lock stays visible as an
      attribute.
- [ ] Hide inputs with a default label shortens the dropdowns, while the
      input an output is watching stays listed.

## What to send back

The dump and announcement from step 1, the debug log of the session, and the
integration's diagnostics (Settings → Devices & services → Blackmagic
Videohub → ⋮ → Download diagnostics). Diagnostics already leave out the
address and the unique id. The dump and the log contain your network
addresses and labels, so look them over before sharing them publicly.
