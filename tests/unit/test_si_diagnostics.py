from dataclasses import replace

from mas_sandbox.rl import si_diagnostics as diagnostic
from mas_sandbox.rl.evolution import DEFAULT, evaluate_cases, total


def test_diagnostics_match_original_scores_and_partition_failures():
    cases = (("", 700000), ("_maze", 700002), ("", 700003))
    games = []
    rows = diagnostic.evaluate(DEFAULT, cases, games=games)
    assert len(games) == len(cases)
    assert all(row["games"] == 1 for row in games)
    assert [row["score"] for row in games] == [r.score for r in evaluate_cases(DEFAULT, cases)]
    for key in diagnostic.COUNTERS:
        assert rows[""][key] == games[0][key] + games[2][key]
    for suffix, row in rows.items():
        old = total(evaluate_cases(DEFAULT, tuple(c for c in cases if c[0] == suffix)))
        for key in old._fields:
            assert row[key] == getattr(old, key)
        assert row["agents"] == 3 * row["games"]
        assert (
            row["unseen"] + row["seen_not_arrived"] + row["arrived_not_escaped"] + row["escaped"]
            == row["agents"]
        )
        assert row["seen_exhausted"] <= row["exhausted"]
        assert row["collided"] <= row["collisions"]
        assert row["lost_agents"] <= row["agents"] - row["escaped"]


def test_exit_discovery_uses_observations_not_hidden_world(monkeypatch):
    original = diagnostic.EpisodeRunner

    class BlindRecorder(original):
        def step(self):
            frame = super().step()
            return replace(frame, observations={})

    cases = (("", 700000),)
    normal = diagnostic.evaluate(DEFAULT, cases)[""]
    monkeypatch.setattr(diagnostic, "EpisodeRunner", BlindRecorder)
    hidden = diagnostic.evaluate(DEFAULT, cases)[""]
    assert normal["unseen"] < normal["agents"]
    assert hidden["unseen"] == hidden["agents"]
    assert (
        hidden["seen_exhausted"] == hidden["seen_not_arrived"] == hidden["arrived_not_escaped"] == 0
    )
    assert hidden["score"] == normal["score"]
