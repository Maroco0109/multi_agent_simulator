"""CO-06. Run development layouts only, replay and export linked decision samples."""

import argparse
import csv
import hashlib
import json
import math
import resource
import shutil
import sys
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter_ns

from mas_sandbox.core.communication import RadioState
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.runner.cooperation_study import (
    DEPARTURE_TICK,
    DEV_SEEDS,
    cases,
    layout_hash,
    layouts,
    validate_results,
)
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_metrics import episode_metrics
from mas_sandbox.telemetry.cooperation_samples import extract_samples
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import replay_cooperation

ROOT = Path(__file__).resolve().parents[1]
FREEZE = ROOT / "configs/experiments/co06-freeze.json"


def freeze(config, development, final):
    src = ROOT / "src/mas_sandbox"
    files = [
        *(
            src / name
            for name in (
                "core/cooperation.py",
                "core/communication.py",
                "policies/cooperation.py",
                "policies/cooperation_auction.py",
                "policies/cooperation_motion.py",
                "policies/pathfinding.py",
                "runner/cooperation.py",
                "runner/cooperation_study.py",
                "scenarios/cooperation.py",
                "scenarios/cooperation_maps.py",
                "telemetry/cooperation.py",
                "telemetry/cooperation_log.py",
                "telemetry/cooperation_metrics.py",
                "telemetry/cooperation_samples.py",
            )
        ),
        *(
            src / "core" / name
            for name in (
                "models.py",
                "pathfinding.py",
                "transport.py",
                "rng.py",
                "canonical.py",
                "observation.py",
            )
        ),
        src / "telemetry/recorder.py",
        src / "telemetry/replay.py",
        Path(__file__).resolve(),
    ]
    return {
        "schema": "cooperation.freeze.v1",
        "config": asdict(config),
        "departure_tick": DEPARTURE_TICK,
        "excluded_development_seeds": DEV_SEEDS,
        "development": [asdict(x) for x in development],
        "evaluation": [asdict(x) for x in final],
        "primary": {
            "condition": "normal",
            "contrast": "B-A",
            "minimum_gain_pp": 5,
            "bootstrap": "paired within terrain",
            "replicates": 5000,
            "seed": 42,
            "percentiles": [2.5, 97.5],
            "lower_bound_gt": 0,
        },
        "secondary": {"condition": "dropout", "contrast": "E-D"},
        "sha256": {
            str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(files)
        },
    }


def resources(out):
    if sys.platform == "darwin":
        from si_pilot import resources as mac_resources

        sample = mac_resources()
    else:
        sample = {"pressure": None, "swap_mib": None}
    sample["free_mib"] = shutil.disk_usage(out).free // 2**20
    return sample


def guard(start, now, seconds, size):
    if now["pressure"] is not None and (
        now["pressure"] != 1 or now["swap_mib"] - start["swap_mib"] >= 1024
    ):
        raise RuntimeError("memory budget exceeded")
    if seconds >= 1800 or size >= 2**31 or now["free_mib"] < 20480:
        raise RuntimeError("time or disk budget exceeded")


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def run_case(directory, case, config, excluded):
    layout = case.layout
    spec, state = generate_world(config, layout.seed, layout.terrain)
    if layout_hash(spec, state) != layout.layout_hash:
        raise ValueError("layout drift")
    start = monotonic()
    schedule = {DEPARTURE_TICK: (layout.seat,)} if case.dropout else {}
    recorded = record_cooperation(directory / "run", spec, state, config, case.group, schedule)
    record_seconds = monotonic() - start
    run = replay_cooperation(directory / "run")
    if recorded != run:
        raise ValueError(f"{case.key} replay drift")
    metrics = episode_metrics(run, state, case.departure)
    team, limits = make_team(case.group, config, layout.seed)
    radio = RadioState()
    latency = defaultdict(list)
    for expected in run.frames:
        start_ns = perf_counter_ns()
        frame = advance(
            spec,
            state,
            radio,
            team,
            limits,
            departures=schedule.get(state.tick + 1, ()),
            on_decision_ns=lambda seat, ns: latency[seat].append(ns),
        )
        latency["tick"].append(perf_counter_ns() - start_ns)
        if frame != expected:
            raise ValueError(f"{case.key} recording changed tick {frame.state.tick}")
        state, radio = frame.state, frame.radio
    samples = directory / "decisions.jsonl"
    count = 0
    with samples.open("x", encoding="utf-8") as stream:
        for sample in extract_samples(run, case.key, excluded_episode_ids=excluded):
            stream.write(json.dumps(sample, separators=(",", ":")) + "\n")
            count += 1
    if (
        count != sum(len(f.views) for f in run.frames)
        or metrics["eligible_deliveries"] != metrics["received"]
    ):
        raise ValueError(f"{case.key} missing decisions or deliveries")
    row = dict(
        episode=case.key,
        terrain=layout.terrain,
        seed=layout.seed,
        layout_hash=layout.layout_hash,
        group=case.group,
        scheduled_seat=layout.seat if case.dropout else "",
        **metrics,
        decisions=count,
        sample_bytes=samples.stat().st_size,
        log_bytes=sum(f.stat().st_size for f in (directory / "run").iterdir()),
        checksum=run.checksum,
    )
    return dict(
        row=row,
        latency=latency,
        record_seconds=record_seconds,
        sample_hash=hashlib.sha256(samples.read_bytes()).hexdigest(),
    )


def main(out, create=False):
    start = monotonic()
    out.mkdir(exist_ok=True, parents=True)
    initial = resources(out)
    guard(initial, initial, 0, 0)
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    development = layouts(config)
    final = layouts(config, final=True)
    manifest = json.dumps(freeze(config, development, final), indent=2, sort_keys=True) + "\n"
    if create:
        with FREEZE.open("x") as stream:
            stream.write(manifest)
    if FREEZE.read_text() != manifest:
        raise ValueError("frozen inputs or source changed")
    marker = out / "freeze.json"
    if marker.exists():
        if marker.read_text() != manifest:
            raise ValueError("resume manifest mismatch")
    else:
        if any(out.iterdir()):
            raise ValueError("output directory is not empty")
        marker.write_text(manifest)
    excluded = frozenset(c.key for c in cases(final))
    rows = []
    timing = defaultdict(list)
    record_seconds = 0.0
    size = len(manifest)
    peak_swap = 0.0
    for case in cases(development):
        path = out / case.key
        current = resources(out)
        guard(initial, current, monotonic() - start, size)
        if initial["swap_mib"] is not None:
            peak_swap = max(peak_swap, current["swap_mib"] - initial["swap_mib"])
        if not path.exists():
            with TemporaryDirectory(dir=out) as tmp:
                stage = Path(tmp) / "episode"
                stage.mkdir()
                data = run_case(stage, case, config, excluded)
                (stage / "result.json").write_text(json.dumps(data))
                stage.rename(path)
        else:
            data = json.loads((path / "result.json").read_text())
            previous = replay_cooperation(path / "run")
            if (
                previous.checksum != data["row"]["checksum"]
                or hashlib.sha256((path / "decisions.jsonl").read_bytes()).hexdigest()
                != data["sample_hash"]
            ):
                raise ValueError("resume checksum mismatch")
        if data["row"]["episode"] != case.key:
            raise ValueError("case mismatch")
        rows.append(data["row"])
        for name, values in data["latency"].items():
            timing[name].extend(values)
        record_seconds += data["record_seconds"]
        size += sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        print(len(rows), case.key, rows[-1]["reason"], flush=True)
    validate_results(development, rows)
    guard(initial, resources(out), monotonic() - start, size)
    if len({r["success"] for r in rows}) < 2:
        raise ValueError("degenerate pilot: revise development layouts")
    with (out / "episodes.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report = dict(
        episodes=len(rows),
        success=sum(r["success"] for r in rows),
        ticks=sum(r["ticks"] for r in rows),
        decisions=sum(r["decisions"] for r in rows),
        log_bytes=sum(r["log_bytes"] for r in rows),
        sample_bytes=sum(r["sample_bytes"] for r in rows),
        record_seconds=record_seconds,
        invocation_seconds=monotonic() - start,
        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (2**20 if sys.platform == "darwin" else 1024),
        initial_resources=initial,
        peak_swap_increase_mib=peak_swap if sys.platform == "darwin" else None,
        latency_us={
            k: {"p50": percentile(v, 0.50) / 1000, "p95": percentile(v, 0.95) / 1000}
            for k, v in timing.items()
        },
    )
    (out / "profile.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--create-freeze", action="store_true", help="write a new manifest once")
    args = parser.parse_args()
    main(args.out, args.create_freeze)
