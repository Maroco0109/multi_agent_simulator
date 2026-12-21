"""Reconstruct RL-11 metrics from legal replays and compare matched maps."""

import argparse
import csv
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from final_race import CASES, CONFIGS, MODES, SEEDS, jobs
from hybrid_replay import Mode, replay_metrics

from mas_sandbox.rl.benchmark_data import METHODS, TRAINED, validate_race_row
from mas_sandbox.rl.paired import summarize


def check_file(args):
    out, method, train = args
    rows = []
    mode = Mode.CONDITIONAL if method.endswith("_conditional") else Mode.PURE
    with (out / f"{method}-{train}.jsonl").open() as f:
        for line, (name, seed) in zip(f, CASES, strict=True):
            trace, logged, changes = json.loads(line)
            if trace[:4] != [method, train, name, seed]:
                raise ValueError("Misaligned trajectory")
            metrics = replay_metrics(CONFIGS[name], seed, mode, trace[4], changes)
            if (
                logged["seconds"] != trace[4][-1][2]
                or metrics["score"] != logged["score"]
                or metrics["ticks"] != logged["ticks"]
                or ("escaped" in logged and metrics["escaped"] != logged["escaped"])
            ):
                raise ValueError("Replay mismatch")
            rows.append(
                dict(
                    method=method,
                    train=train,
                    scenario=name,
                    seed=seed,
                    **metrics,
                    seconds=logged["seconds"],
                    calls=logged["calls"],
                    errors=logged["errors"],
                )
            )
    return rows


def verify(out):
    cases = [(out, m, t) for m, t, _, _ in jobs()]
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = [row for group in pool.map(check_file, cases) for row in group]
    with (out / "actions.jsonl").open("w") as f:
        for _, m, t in cases:
            with (out / f"{m}-{t}.jsonl").open() as source:
                for line in source:
                    print(json.dumps(json.loads(line)[0], separators=(",", ":")), file=f)
    with (out / "scores.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("Verified episodes", len(rows))


def panel(rows):
    expected = {
        (m, t, s, n)
        for m in METHODS.union(MODES)
        for t in (SEEDS if m in TRAINED or m in MODES else (0,))
        for s, n in CASES
    }
    groups = defaultdict(list)
    for row in rows:
        key = (row["method"], int(row["train"]), row["scenario"], int(row["seed"]))
        if key not in expected:
            raise ValueError("Unexpected or duplicated episode")
        expected.remove(key)
        groups[key[0]].append(row)
    if expected:
        raise ValueError("Incomplete panel")
    return groups


def by_map(rows):
    scores = defaultdict(int)
    for r in rows:
        scores[r["scenario"], int(r["seed"])] += int(r["score"])
    scale = 3 if len(rows) == len(CASES) else 1
    return [scores[k] * scale for k in CASES]


def report(rows):
    groups = panel(rows)
    for data in groups.values():
        for row in data:
            validate_race_row(row, final=True)
    scores = {m: by_map(data) for m, data in groups.items()}
    for m in sorted(groups, key=lambda m: -sum(scores[m])):
        data = groups[m]
        n = len(data)

        def total(field, data=data):
            return sum(int(r[field]) for r in data)

        stats = summarize(scores["planner"], scores[m], 3)
        lo, hi = stats["ci95"]
        values = [
            stats["mean"],
            *(sum(int(r["score"]) for r in data if r["scenario"] == s) * 3 / n for s in CONFIGS),
            total("escaped") * 100 / (3 * n),
            total("secured") / n,
            total("collisions") * 100 / total("decisions"),
            total("exhausted") * 100 / (3 * n),
            total("timeout") * 100 / (3 * n),
        ]
        print(
            "|",
            m,
            "|",
            " | ".join(f"{v:.2f}" for v in values),
            f"| {stats['delta']:+.2f} [{lo:.2f}, {hi:.2f}] |",
        )
    for m in ("none", "visits"):
        for group in ("base", "loop", "fork", "all"):
            indices = [i for i, (s, _) in enumerate(CASES) if group in (s, "all")]
            a, b = ([scores[k][i] for i in indices] for k in (m, m + "_conditional"))
            stats = summarize(a, b, 3)
            print(m, group, stats["delta"], stats["ci95"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=Path("docs/experiments/19-race.csv"))
    with parser.parse_args().csv.open() as f:
        report(csv.DictReader(f))
