"""Validate and summarize aligned final benchmark episodes."""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path

from mas_sandbox.rl.benchmark_data import CASES, METHODS, STEP_LIMIT, TIME_LIMIT, training_seeds
from mas_sandbox.rl.paired import summarize

COUNTERS = (
    "score",
    "escaped",
    "ticks",
    "step_score",
    "time_score",
    "calls",
    "errors",
    "inputs",
    "outputs",
)
type Row = dict[str, int | float | str]


def report(folder: Path) -> dict[str, dict[str, object]]:
    groups: dict[str, dict[tuple[int, str, int], Row]] = {}
    with (folder / "scores.csv").open(newline="") as file:
        reader = csv.DictReader(file)
        required = {"method", "train", "scenario", "seed", "seconds", *COUNTERS}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("Missing required CSV columns")
        for raw in reader:
            method, scenario = raw["method"], raw["scenario"]
            train, seed = int(raw["train"]), int(raw["seed"])
            values = {key: int(raw[key]) for key in COUNTERS}
            row: Row = dict(values)
            seconds = float(raw["seconds"])
            if not method or not math.isfinite(seconds) or seconds < 0:
                raise ValueError("Invalid method or elapsed time")
            if any(int(row[key]) < 0 for key in COUNTERS) or int(row["escaped"]) > 3:
                raise ValueError("Invalid score or counter")
            score, escaped, ticks = values["score"], values["escaped"], values["ticks"]
            if (
                not 1 <= ticks <= 200
                or not 20 * escaped <= score <= 20 * escaped + 120
                or (not escaped and score)
            ):
                raise ValueError("Impossible ADV-08 episode totals")
            for budget, finished in (
                ("step_score", ticks <= STEP_LIMIT),
                ("time_score", seconds <= TIME_LIMIT),
            ):
                if values[budget] > score or (finished and values[budget] != score):
                    raise ValueError(f"Inconsistent {budget}")
            row["seconds"] = seconds
            episode_key = train, scenario, seed
            group = groups.setdefault(method, {})
            if episode_key in group:
                raise ValueError(f"Duplicate episode for {method}: {episode_key}")
            group[episode_key] = row
    if "planner" not in groups:
        raise ValueError("Planner baseline required")
    if set(groups) != METHODS:
        raise ValueError("Expected all ten benchmark methods")
    for method, group in groups.items():
        trains = training_seeds(method)
        expected = {(train, scenario, seed) for train in trains for scenario, seed in CASES}
        if set(group) != expected:
            raise ValueError(f"Incomplete or unexpected coverage for {method}")
    base = [int(groups["planner"][0, scenario, seed]["score"]) for scenario, seed in CASES]
    result: dict[str, dict[str, object]] = {}
    for method, group in sorted(groups.items()):
        trains = training_seeds(method)
        scale = len(trains)
        scores = [
            sum(int(group[train, scenario, seed]["score"]) for train in trains)
            for scenario, seed in CASES
        ]
        stats = summarize([value * scale for value in base], scores, scale)
        rows = list(group.values())
        times = sorted(float(row["seconds"]) for row in rows)
        stats.update(
            escape_rate=sum(int(row["escaped"]) for row in rows) / (3 * len(rows)),
            mean_seconds=statistics.fmean(times),
            p95_seconds=times[math.ceil(0.95 * len(times)) - 1],
        )
        for key in ("step_score", "time_score"):
            stats[key] = statistics.fmean(int(row[key]) for row in rows)
        for key in ("calls", "errors", "inputs", "outputs"):
            stats[key] = sum(int(row[key]) for row in rows)
        for scenario in ("loop", "fork"):
            stats[scenario] = statistics.fmean(
                int(row["score"]) for (_, name, _), row in group.items() if name == scenario
            )
        result[method] = stats
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    (folder / "report.json").write_text(json.dumps(report(folder), indent=2) + "\n")


if __name__ == "__main__":
    main()
