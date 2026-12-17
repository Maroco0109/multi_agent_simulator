import csv

import pytest

from mas_sandbox.rl.benchmark_data import CASES, METHODS, TRAINED
from mas_sandbox.rl.benchmark_report import report


def rows():
    return [
        dict(
            method=method,
            train=train,
            scenario=scenario,
            seed=seed,
            score=score,
            escaped=2,
            ticks=110,
            seconds=0.5,
            step_score=30,
            time_score=40,
            calls=1,
            errors=0,
            inputs=10,
            outputs=2,
        )
        for method in sorted(METHODS)
        for train in ([11, 22, 33] if method in TRAINED else [0])
        for scenario, seed in CASES
        for score in [60 if method not in TRAINED else {11: 70, 22: 80, 33: 90}[train]]
    ]


def write(folder, data):
    with (folder / "scores.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def test_averages_training_seeds_before_pairing(tmp_path):
    data = rows()
    write(tmp_path, list(reversed(data)))
    result = report(tmp_path)
    stats = result["evolution"]
    assert stats["mean"] == stats["median"] == stats["loop"] == stats["fork"] == 80
    assert stats["std"] == 0
    assert stats["delta"] == 20
    assert stats["ci95"] == [20, 20]
    assert (stats["wins"], stats["ties"], stats["losses"]) == (30, 0, 0)
    assert stats["escape_rate"] == pytest.approx(2 / 3)
    assert stats["calls"] == 90
    assert stats["inputs"] == 900
    assert stats["mean_seconds"] == stats["p95_seconds"] == 0.5
    assert stats["step_score"] == 30
    assert stats["time_score"] == 40
    assert result["planner"]["ties"] == 30


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: [r for r in data if r["method"] != "goal"],
        lambda data: data[:-1],
        lambda data: data + data[:1],
        lambda data: [r for r in data if r["train"] != 33],
        lambda data: [r for r in data if r["method"] != "planner"],
        lambda data: [{**r, "seconds": "nan"} for r in data],
        lambda data: [{**r, "escaped": 4} for r in data],
        lambda data: [{**r, "scenario": "rooms"} for r in data],
    ],
    ids=[
        "missing_method",
        "missing",
        "duplicate",
        "missing_train",
        "missing_baseline",
        "nan",
        "escaped",
        "map",
    ],
)
def test_rejects_invalid_coverage_and_values(tmp_path, mutation):
    write(tmp_path, mutation(rows()))
    with pytest.raises(ValueError):
        report(tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        {"step_score": 181},
        {"time_score": 181},
        {"score": 999},
        {"ticks": 0},
        {"ticks": 201},
        {"score": 30, "escaped": 2},
        {"ticks": 80, "step_score": 10},
        {"seconds": 0.09, "time_score": 0},
    ],
)
def test_rejects_impossible_totals(tmp_path, change):
    data = rows()
    data[0].update(change)
    write(tmp_path, data)
    with pytest.raises(ValueError):
        report(tmp_path)
