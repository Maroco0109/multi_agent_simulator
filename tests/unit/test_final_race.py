import csv
import json
from pathlib import Path

import pytest

from mas_sandbox.rl.evolution import config


@pytest.fixture
def race(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    import final_scores

    return final_scores


def test_panel_rejects_missing_or_duplicate_cases(race):
    rows = [
        dict(method=m, train=t, scenario=s, seed=n, score=10)
        for m in race.METHODS.union(race.MODES)
        for t in (race.SEEDS if m in race.TRAINED or m in race.MODES else (0,))
        for s, n in race.CASES
    ]
    groups = race.panel(rows[::-1])
    assert len(groups) == 16
    assert race.by_map(groups["planner"]) == race.by_map(groups["visits"]) == [30] * 45
    for invalid in (rows[:-1], rows + [rows[-1]]):
        with pytest.raises(ValueError):
            race.panel(invalid)


def test_replay_checks_real_interventions(race):
    with Path("docs/experiments/18-replays.jsonl").open() as f:
        record = next(r for r in map(json.loads, f) if r["changes"])
    row = record["row"]

    cfg = config("_rooms")
    args = cfg, row["world"], race.Mode.CONDITIONAL, record["steps"], record["changes"]
    result = race.replay_metrics(*args)
    assert result["escaped"] == row["escaped"]
    record["changes"][0][2] = "invalid"
    with pytest.raises(ValueError, match="Intervention"):
        race.replay_metrics(*args)


@pytest.mark.parametrize(
    "bad",
    [
        {"score": "999"},
        {"escaped": "4"},
        {"overrides": "-1"},
        {"seconds": "nan"},
        {"collisions": "99999"},
        {"exhausted": "3"},
    ],
)
def test_report_rejects_impossible_episode(race, bad, monkeypatch):

    with Path("docs/experiments/19-race.csv").open() as f:
        rows = list(csv.DictReader(f))
    rows[0].update(bad)
    monkeypatch.setattr(race, "summarize", lambda *args: pytest.fail("paired invalid rows"))
    with pytest.raises(ValueError):
        race.report(rows)


def test_hybrid_summary_rejects_inconsistent_intervention_counts(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import hybrid_summary

    with Path("docs/experiments/18-hybrid.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["model"] == "planner" and r["group"] == "fresh"]
    assert len(hybrid_summary.scores(rows, 1)) == 30
    rows[0]["overrides"] = "1"
    with pytest.raises(ValueError):
        hybrid_summary.scores(rows, 1)
