"""Summarize RL-10 by paired world, checking the frozen RL-09 baselines."""

import csv
from collections import defaultdict
from pathlib import Path

from mas_sandbox.rl.benchmark_data import validate_race_row
from mas_sandbox.rl.hybrid import Mode
from mas_sandbox.rl.paired import summarize


def scores(rows, scale):
    totals = defaultdict(int)
    seeds = {"0"} if scale == 1 else {"11", "22", "33"}
    pairs = {(r["world"], r["seed"]) for r in rows}
    for row in rows:
        validate_race_row(row, final=False)
        totals[row["world"]] += int(row["score"])
    if (
        len(rows) != 30 * scale
        or len(totals) != 30
        or pairs != {(world, seed) for world in totals for seed in seeds}
    ):
        raise ValueError("Incomplete panel")
    return dict(sorted(totals.items()))


def main():
    root = Path("docs/experiments")
    groups = defaultdict(list)
    with (root / "17-memory.csv").open() as f:
        baseline = {(r["mode"], r["seed"], r["group"], r["world"]): r for r in csv.DictReader(f)}
    with (root / "18-hybrid.csv").open() as f:
        for row in csv.DictReader(f):
            model, group, mode = row["model"], row["group"], row["mode"]
            groups[model, group, mode].append(row)
            if model != "planner" and mode == "pure":
                old = baseline[model, row["seed"], group, row["world"]]
                for key in (
                    "score",
                    "escaped",
                    "secured",
                    "seen",
                    "arrived",
                    "ticks",
                    "action_seed",
                ):
                    if old["duration" if key == "ticks" else key] != row[key]:
                        raise ValueError((key, row))
    expected = {
        (model, group, mode)
        for group in ("fresh", "rooms")
        for model in ("none", "visits", "planner")
        for mode in ((Mode.PURE,) if model == "planner" else Mode)
    }
    if groups.keys() != expected:
        raise ValueError("Missing policy or map group")
    print("model group mode score escape% secured/game exhausted% triggered% changed% delta CI95")
    for (model, group, mode), rows in groups.items():
        n = len(rows)
        scale = 1 if model == "planner" else 3

        a = scores(groups[model, group, "pure"], scale)
        b = scores(rows, scale)
        if a.keys() != b.keys():
            raise ValueError("Unpaired worlds")
        stats = summarize(list(a.values()), list(b.values()), scale)

        def total(key, rows=rows):
            return sum(int(r[key]) for r in rows)

        values = [
            total("score") / n,
            total("escaped") * 100 / (3 * n),
            total("secured") / n,
            total("exhausted") * 100 / (3 * n),
            total("triggered") * 100 / total("decisions"),
            total("overrides") * 100 / total("decisions"),
            stats["delta"],
            *stats["ci95"],
        ]
        print(model, group, mode, *(f"{v:.2f}" for v in values))


if __name__ == "__main__":
    main()
