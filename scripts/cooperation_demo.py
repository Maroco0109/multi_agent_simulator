"""Generate the four observer-only CO-08 traces from frozen CO-07 episodes."""

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cooperation_final import locked_inputs
from cooperation_pilot import ROOT

from mas_sandbox.runner.cooperation_study import DEPARTURE_TICK, layout_hash
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import replay_cooperation

OUTPUT = ROOT / "docs/demo/co08-data.js"
SEED = 605006


def point(p):
    return [p.x, p.y]


def snapshot(frame):
    state = frame.state
    return {
        "cargo": point(state.cargo),
        "pair": state.pair,
        "supplies": list(map(point, state.supplies)),
        "agents": {a.agent_id: [*point(a.position), a.energy] for a in state.agents},
        "sent": [[m.sender, m.kind, m.target] for m in frame.radio.pending],
        "departed": frame.departures,
        "end": state.reason,
    }


def verified_replays(directory):
    config, batch = locked_inputs()
    layout = next(item for item in batch if item.seed == SEED)
    spec, initial = generate_world(config, SEED, layout.terrain)
    with (ROOT / "docs/experiments/42-co07-episodes.csv").open() as stream:
        rows = {
            r["group"]: r
            for r in csv.DictReader(stream)
            if int(r["seed"]) == SEED and bool(r["scheduled_seat"]) == (r["group"] in "DE")
        }
    runs = {}
    for group in "ABDE":
        row = rows[group]
        seat = layout.seat if group in "DE" else ""
        if row["layout_hash"] != layout_hash(spec, initial) or row["scheduled_seat"] != seat:
            raise ValueError("CO-07 layout or departure mismatch")
        path = directory / group
        schedule = {DEPARTURE_TICK: (seat,)} if seat else {}
        live = record_cooperation(path, spec, initial, config, group, schedule)
        replay = replay_cooperation(path)
        if (
            live != replay
            or replay.checksum != row["checksum"]
            or len(replay.frames) != int(row["ticks"])
        ):
            raise ValueError(f"CO-07 replay mismatch: {group}")
        runs[group] = replay
    return spec, runs


def build(directory):
    spec, runs = verified_replays(directory)
    return {
        "seed": SEED,
        "tiles": [[t.name for t in line] for line in spec.grid.tiles],
        "runs": {group: list(map(snapshot, replay.frames)) for group, replay in runs.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        data = build(Path(tmp))
    text = "const cooperation = " + json.dumps(data, separators=(",", ":")) + ";\n"
    if args.check:
        if OUTPUT.read_text() != text:
            raise SystemExit("CO-08 replay data mismatch")
    else:
        OUTPUT.write_text(text)
    print("CO-08 replay frames:", sum(map(len, data["runs"].values())))


if __name__ == "__main__":
    main()
