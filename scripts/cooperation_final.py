"""CO-07: execute the locked evaluation, never export training examples."""

import argparse
import csv
import hashlib
import json
import resource
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter_ns

from cooperation_pilot import FREEZE, ROOT, freeze, guard, percentile, resources

from mas_sandbox.core.communication import RadioState
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.runner.cooperation_study import (
    DEPARTURE_TICK,
    cases,
    layout_hash,
    layouts,
    validate_results,
)
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_metrics import episode_metrics
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import replay_cooperation


def locked_inputs():
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    final = layouts(config, final=True)
    expected = json.dumps(freeze(config, layouts(config), final), indent=2, sort_keys=True) + "\n"
    if FREEZE.read_text() != expected:
        raise ValueError("CO-06 freeze mismatch: refusing to run evaluation")
    return config, final


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(directory, case, config):
    layout = case.layout
    spec, initial = generate_world(config, layout.seed, layout.terrain)
    if layout_hash(spec, initial) != layout.layout_hash:
        raise ValueError(f"{case.key}: initial state drift")
    schedule = {DEPARTURE_TICK: (layout.seat,)} if case.dropout else {}
    if not directory.exists():
        with TemporaryDirectory(dir=directory.parent) as tmp:
            stage = Path(tmp) / "run"
            live = record_cooperation(stage, spec, initial, config, case.group, schedule)
            replay = replay_cooperation(stage)
            if live != replay:
                raise ValueError(f"{case.key}: replay mismatch")
            stage.rename(directory)
    else:
        replay = replay_cooperation(directory)
    header = json.loads((directory / "cooperation.json").read_text())
    if (
        replay.spec != spec
        or header["group"] != case.group
        or header["schedule"] != {str(t): list(names) for t, names in schedule.items()}
    ):
        raise ValueError(f"{case.key}: replay metadata mismatch")
    # Execute once more without recording. Only this pass contributes latency samples.
    policies, limits = make_team(case.group, config, layout.seed)
    radio, state = RadioState(), initial
    latency = defaultdict(list)
    for expected in replay.frames:
        start = perf_counter_ns()
        frame = advance(
            spec,
            state,
            radio,
            policies,
            limits,
            departures=schedule.get(state.tick + 1, ()),
            on_decision_ns=lambda seat, ns: latency[seat].append(ns),
        )
        latency["tick"].append(perf_counter_ns() - start)
        if frame != expected:
            raise ValueError(f"{case.key}: repeat mismatch at {state.tick + 1}")
        state, radio = frame.state, frame.radio
    metrics = episode_metrics(replay, initial, case.departure)
    row = dict(
        episode=case.key,
        terrain=layout.terrain,
        seed=layout.seed,
        layout_hash=layout.layout_hash,
        group=case.group,
        scheduled_seat=layout.seat if case.dropout else "",
        **metrics,
        decisions=sum(len(f.views) for f in replay.frames),
        log_bytes=sum(
            (directory / name).stat().st_size
            for name in ("cooperation.json", "events.jsonl", "summary.json")
        ),
        checksum=replay.checksum,
    )
    return row, latency


def main(out):
    start = monotonic()
    out.mkdir(exist_ok=True, parents=True)
    initial = resources(out)
    guard(initial, initial, 0, 0)
    config, final = locked_inputs()
    marker = out / "evaluation.json"
    signature = {
        "split": "evaluation",
        "freeze_sha256": checksum(FREEZE),
        "runner_sha256": checksum(Path(__file__)),
        "episodes": 720,
    }
    if marker.exists():
        if json.loads(marker.read_text()) != signature:
            raise ValueError("evaluation version mismatch")
    elif any(out.iterdir()):
        raise ValueError("choose a new evaluation directory")
    else:
        marker.write_text(json.dumps(signature, indent=2) + "\n")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    peak_swap = 0.0
    resumed = 0
    rows = []
    latency = defaultdict(list)
    for case in cases(final):
        sample = resources(out)
        guard(initial, sample, monotonic() - start, size)
        if sample["swap_mib"] is not None:
            peak_swap = max(peak_swap, sample["swap_mib"] - initial["swap_mib"])
        destination = out / case.key
        existing = destination.exists()
        row, times = evaluate(destination, case, config)
        if existing:
            resumed += 1
        else:
            size += row["log_bytes"]
        for name, values in times.items():
            latency[name].extend(values)
        rows.append(row)
        if len(rows) % 12 == 0:
            print(
                f"{len(rows)}/720 {case.layout.terrain} {monotonic() - start:.1f}s",
                flush=True,
            )
    guard(initial, resources(out), monotonic() - start, size)
    validate_results(final, rows)
    if len(rows) != 720 or locked_inputs() != (config, final):
        raise ValueError("evaluation changed during execution")
    with (out / "episodes.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report = dict(
        **signature,
        csv_sha256=checksum(out / "episodes.csv"),
        resumed=resumed,
        ticks=sum(r["ticks"] for r in rows),
        decisions=sum(r["decisions"] for r in rows),
        log_bytes=sum(r["log_bytes"] for r in rows),
        elapsed_seconds=monotonic() - start,
        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (2**20 if sys.platform == "darwin" else 1024),
        initial_resources=initial,
        peak_swap_increase_mib=peak_swap if initial["swap_mib"] is not None else None,
        latency_us={
            k: {"p50": percentile(v, 0.5) / 1000, "p95": percentile(v, 0.95) / 1000}
            for k, v in latency.items()
        },
    )
    (out / "profile.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args().out)
