import csv

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.qlearning import action_key, state_key
from mas_sandbox.rl.reward_study import Trace
from tests.unit.test_hybrid import view


def test_trace_records_exit_before_choosing_and_preserves_table():
    obs = view(3)
    table = {state_key(obs, 4): {action_key(Action.move(Direction.W)): 1.0}}
    model = Trace(seed=11, version=4, table=table)
    model.choose(obs, DeterministicRng(2), 0)
    assert model.first_seen == obs.tick
    assert model.first_arrival == obs.tick
    assert table == {state_key(obs, 4): {action_key(Action.move(Direction.W)): 1.0}}


def test_rejects_swapped_checkpoint_before_scoring(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import final_tiny

    prefix = tmp_path / "A"
    monkeypatch.setitem(final_tiny.CANDIDATES, "A", str(prefix))
    Trace(seed=22, version=2, episodes=5000).save(tmp_path / "A-11.json")
    with pytest.raises(ValueError, match="A-11"):
        final_tiny.run(("A", 11))


def test_zero_wins_have_no_path_efficiency(monkeypatch, capsys):
    monkeypatch.syspath_prepend("scripts")
    import final_tiny_summary as summary

    with open("docs/experiments/19-tiny.csv") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if row["policy"] == "A":
            row.update(success="0", efficiency="", exhausted="1", timeout="0")
    monkeypatch.setattr(summary, "summarize", lambda *args: {"ci95": [0, 0], "delta": 0})
    summary.report(rows)
    assert "| A | 0.00 | 0.00 [0.00, 0.00] | — |" in capsys.readouterr().out
    for bad in (
        dict(success="2"),
        dict(exhausted="-1", timeout="2"),
        dict(decisions="0"),
        dict(unknown_actions="-1"),
        dict(unknown_states="99"),
    ):
        with pytest.raises(ValueError):
            summary.report([{**rows[0], **bad}, *rows[1:]])
