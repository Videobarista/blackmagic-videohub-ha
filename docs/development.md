# Development

Notes for working on this integration. Users with a Videohub don't need any
of this.

## Running the checks locally

```bash
pip install -r requirements_test.txt -r requirements_lint.txt
pytest --cov=custom_components.blackmagic_videohub --cov-fail-under=95
ruff check . && ruff format --check .
python3 scripts/check_local_only.py
```

The tests use Home Assistant's own test package, `pytest-homeassistant`, on
the same version as `homeassistant` itself; that version needs Python 3.14.2
or newer. Coverage below 95 % fails the Tests workflow.

hassfest and the Marketplace validation (the HACS action, which the
Marketplace catalog still uses) run in their own workflows, straight from
their images, and fail on warnings as well as errors, the way the catalog
check does.

## The Videohub simulator

`tools/videohub_sim.py` is a Videohub Server simulator. It serves the real
protocol, so Home Assistant can add it like a real device: a full dump on
connect, updates pushed to every client, ACK and NAK, and locks owned per
client address.

```bash
# A 20x20 on the default port, behaving like current firmware (protocol 2.8)
python3 tools/videohub_sim.py

# Strictly as the published v2.3 document describes it
python3 tools/videohub_sim.py --protocol 2.3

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

The tests in `tests/test_protocol_live.py` run the real protocol client
against this simulator on the loopback address, in both protocol modes.

## Testing on real hardware

See [hardware-test.md](hardware-test.md).
