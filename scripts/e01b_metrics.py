"""Verify recorded experiments and emit seed-level E01b and F13 metrics as JSON."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

from mas_sandbox.telemetry.replay import load_run, verify_run


def paired(a: dict[int, float], b: dict[int, float]) -> dict[str, object]:
    """Paired seed differences, with ties excluded from the exact sign test."""
    if not a or a.keys() != b.keys():
        raise ValueError("Paired conditions must contain identical nonempty seed sets")
    values = [b[s] - a[s] for s in sorted(a)]
    wins, losses = sum(v > 0 for v in values), sum(v < 0 for v in values)
    n = wins + losses
    p = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2**n)
    rng = random.Random(42)
    draws = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(5000))
    return {
        "bootstrap_95": [draws[124], draws[4874]],
        "n": len(values),
        "mean_difference": statistics.mean(values),
        "sd_difference": statistics.stdev(values) if len(values) > 1 else None,
        "wins": wins,
        "ties": len(values) - n,
        "losses": losses,
        "sign_test_p": p,
        "seed_differences": dict(zip(sorted(a), values, strict=True)),
    }


def discovery(grid: list[str], radius: int, events: list[dict]) -> dict[str, int]:
    """First decision Tick seeing an exit, using current Manhattan vision without occlusion."""
    exits = [(x, y) for y, row in enumerate(grid) for x, tile in enumerate(row) if tile == "E"]
    first = {}
    for event in events:
        for agent in event["agents"]:
            # Inactive agents have no decision and cannot make new observations.
            if agent["latency_ns"] is None:
                continue
            x, y = agent["position_before"]
            if any(abs(x - ex) + abs(y - ey) <= radius for ex, ey in exits):
                first.setdefault(agent["agent_id"], event["tick"])
    return first


def evaluate(directory: Path) -> dict:
    with (directory / "episodes.csv").open() as handle:
        episodes = list(csv.DictReader(handle))
    with (directory / "agents.csv").open() as handle:
        agents = list(csv.DictReader(handle))
    if not episodes or any(row["status"] != "completed" for row in episodes):
        raise ValueError("All episodes must be completed")
    by_lineup = defaultdict(list)
    observations = defaultdict(list)
    latencies = defaultdict(list)
    verified_ticks = 0
    for row in episodes:
        folder = directory / "episodes" / row["episode"]
        report = verify_run(load_run(folder))
        if not report.ok:
            raise ValueError(f"Replay mismatch in {folder}: {report}")
        verified_ticks += report.ticks_checked
        initial = json.loads((folder / "initial_state.json").read_text())
        events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
        found = discovery(
            initial["spec"]["grid"], initial["spec"]["rules"]["vision_radius"], events
        )
        members = [
            a
            for a in agents
            if a["lineup"] == row["lineup"]
            and a["seed"] == row["seed"]
            and a["rotation"] == row["rotation"]
        ]
        if len(members) != len(initial["spec"]["agent_ids"]):
            raise ValueError(f"Agent CSV mismatch in {folder}")
        row["exhaustion_rate"] = statistics.fmean(a["final_status"] == "EXHAUSTED" for a in members)
        row["revisit_rate"] = statistics.fmean(float(a["revisit_rate"]) for a in members)
        for a in members:
            observations[row["lineup"]].append((found.get(a["agent_id"]), int(a["extracted"])))
        latencies[row["lineup"]].extend(
            a["latency_ns"]
            for event in events
            for a in event["agents"]
            if a["latency_ns"] is not None
        )
        by_lineup[row["lineup"]].append(row)
    result = {
        "verified_episodes": len(episodes),
        "verified_ticks": verified_ticks,
        "conditions": {},
        "contrasts": {},
    }
    seeds = {}
    measures = (
        "team_score",
        "extraction_rate",
        "total_secured_loot",
        "exhaustion_rate",
        "revisit_rate",
    )
    for lineup, rows in by_lineup.items():
        metrics = {}
        for metric in measures:
            groups = defaultdict(list)
            for row in rows:
                groups[int(row["seed"])].append(float(row[metric]))
            values = {seed: statistics.mean(v) for seed, v in groups.items()}
            seeds[lineup, metric] = values
            metrics[metric] = {
                "mean": statistics.mean(values.values()),
                "median": statistics.median(values.values()),
                "seed_values": values,
            }
        obs = observations[lineup]
        seen = [tick for tick, _ in obs if tick is not None]
        samples = sorted(latencies[lineup])
        members = [a for a in agents if a["lineup"] == lineup]
        metrics.update(
            {
                "agents": len(obs),
                "discovered": len(seen),
                "unseen_rate": 1 - len(seen) / len(obs),
                "first_discovery_tick_mean_seen_only": statistics.mean(seen) if seen else None,
                "extraction_rate_seen_only": sum(
                    success for tick, success in obs if tick is not None
                )
                / len(seen)
                if seen
                else None,
                "revisit_rate_agent_mean": statistics.mean(
                    float(a["revisit_rate"]) for a in members
                ),
                "invalid_rate_agent_mean": statistics.fmean(
                    float(a["invalid_rate"]) for a in members
                ),
                "fallback_rate_agent_mean": statistics.mean(
                    float(a["fallback_rate"]) for a in members
                ),
                "latency_p95_ns": samples[math.ceil(0.95 * len(samples)) - 1] if samples else None,
            }
        )
        result["conditions"][lineup] = metrics
    for a, b in (
        ("G", "M"),
        ("F", "FM"),
        ("G", "F"),
        ("M", "FM"),
        ("G", "U"),
        ("P0", "P"),
        ("FM", "P"),
    ):
        if a in by_lineup and b in by_lineup:
            result["contrasts"][f"{b}-{a}"] = {
                m: paired(seeds[a, m], seeds[b, m]) for m in measures
            }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.directory), ensure_ascii=False, indent=2))
