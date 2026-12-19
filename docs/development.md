# Development

Notes for working on this integration. Users with a Videohub don't need any
of this.

## Running the checks locally

```bash
pip install -r requirements_test.txt -r requirements_lint.txt
pytest
ruff check . && ruff format --check .
python3 scripts/check_local_only.py
```

The test harness needs Python 3.14 (see `requirements_test.txt`).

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
