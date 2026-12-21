from dataclasses import replace

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction
from mas_sandbox.rl.curriculum import Progress, advance, contract, restore, save
from mas_sandbox.rl.curriculum_maps import build_maps
from mas_sandbox.rl.qlearning import Bonus, QLearner, episode
from mas_sandbox.rl.reward_study import Trace
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config


@pytest.mark.parametrize(
    ("mode", "extra"), [(Bonus.BASE, 0), (Bonus.DISCOVERY, 2), (Bonus.VISIT, 0.3)]
)
def test_repeat_crossings_do_not_farm_bonus(monkeypatch, mode, extra):
    cfg = layout(load_scenario_config(TINY), 0, 3, 12)
    learner = QLearner(version=4)
    for _ in range(2):
        # See the exit, wait, leave sight, revisit the same tile, then extract.
        actions = iter(
            [
                Action.move(Direction.E),
                Action.wait(),
                Action.move(Direction.W),
                *[Action.move(Direction.E)] * 3,
                Action.extract(),
            ]
        )
        monkeypatch.setattr(learner, "choose", lambda *args, actions=actions: next(actions))
        row = episode(cfg, learner, 42, training=True, bonus=mode)
        assert row["reward"] == pytest.approx(20 - 0.6 + extra)
        assert row["score"] == 20 and row["ticks"] == 7


def test_initial_view_and_wait_are_not_rewarded(monkeypatch):
    cfg = layout(load_scenario_config(TINY), 0, 1, 12)
    learner = QLearner(version=4)
    monkeypatch.setattr(learner, "choose", lambda *args: Action.wait())
    for bonus in Bonus:
        row = episode(cfg, learner, 42, training=True, bonus=bonus, training_budget=(0, 3))
        assert row["reward"] == pytest.approx(-0.3)
    with pytest.raises(ValueError, match="training"):
        episode(cfg, learner, 42, bonus=Bonus.VISIT)


def test_trace_counts_moves_and_timeout_without_training():
    cfg = layout(load_scenario_config(TINY), 0, 1, 12)
    cfg = replace(cfg, rules=replace(cfg.rules, max_ticks=4))
    probe = Trace(
        version=2,
        table={"0,0,30,0,4": {"MOVE:E": 1}, "1,0,29,0,3": {"WAIT": 1}, "1,0,28,0,2": {"MOVE:W": 1}},
    )
    result = episode(cfg, probe, 42, diagnostics=True)
    assert result["timeout"] == 1 and result["exhausted"] == 0
    assert probe.first_seen == 1 and probe.first_arrival == 2
    assert probe.revisits == 1 and len(probe.positions) == 2
    assert len(probe.table) == 3


def test_reward_contract_and_resume(tmp_path):
    stages = build_maps()
    mode = Bonus.VISIT
    learner = QLearner(version=4)
    state = Progress()
    advance(learner, state, stages, True, 100, 300, bonus=mode)
    path = tmp_path / "q.json"
    sig = contract(stages, 42, "mixed-visit-v1")
    save(path, learner, state, sig)
    with pytest.raises(ValueError, match="mismatch"):
        restore(path, contract(stages, 42, "mixed-discovery-v1"))
    resumed, cursor = restore(path, sig)
    for m, s in [(learner, state), (resumed, cursor)]:
        advance(m, s, stages, True, 300, 300, bonus=mode)
    assert learner == resumed and state == cursor
