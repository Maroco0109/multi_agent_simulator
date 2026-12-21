import csv
from dataclasses import replace

import pytest

from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import build_observation, public_rules_from
from mas_sandbox.rl import relative_study
from mas_sandbox.rl.qlearning import QLearner, state_key, train
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world


def observed(x, y, target):
    cfg = layout(load_scenario_config(TINY), 0, target, 12)
    spec, state = generate_world(cfg, 42)
    agent = replace(state.agents[0], position=Position(x, y))
    return build_observation(
        spec, replace(state, agents=(agent,)), spec.agent_ids[0], public_rules_from(spec, 10, 20)
    )


def test_translated_observations_share_relative_key():
    a, b = observed(3, 4, 24), observed(1, 1, 7)
    assert state_key(a) != state_key(b)
    assert state_key(a, 4) == state_key(b, 4) == "1,0,1,0,30,0,40"
    assert state_key(observed(3, 4, 22), 4).startswith("1,0,-1,0,")
    assert state_key(observed(3, 4, 18), 4).startswith("1,0,0,-1,")


def test_hidden_exits_are_indistinguishable_from_each_other():
    hidden = observed(0, 0, 24)
    assert state_key(hidden, 4) == state_key(observed(0, 0, 4), 4) == "0,0,?,?,30,0,40"
    assert state_key(observed(4, 4, 24), 4) == "1,1,0,0,30,0,40"
    assert state_key(replace(hidden, tick=2), 4) != state_key(hidden, 4)


def test_relative_study_evaluation_preserves_training(tmp_path, monkeypatch):
    monkeypatch.setattr(relative_study, "STAGES", (0, 5, 10))
    monkeypatch.setattr(relative_study, "TRIALS", range(3000, 3001))
    monkeypatch.setattr(relative_study, "layouts", lambda: [("base", 0, 24, 12)])
    relative_study.run((tmp_path, 11, "C"))
    full = QLearner(seed=11, version=4)
    train(load_scenario_config(TINY), full, 10)
    path = tmp_path / "C-11.json"
    assert QLearner.load(path) == full
    rows = list(csv.DictReader((tmp_path / "C-11.csv").read_text().splitlines()))
    assert [r["episodes"] for r in rows] == ["0", "5", "10"]
    assert rows[0]["unseen_states"] == rows[0]["decisions"]
    path.write_text(path.read_text().replace("visible-on-exit-dx-dy", "xy"))
    with pytest.raises(ValueError, match="checkpoint"):
        QLearner.load(path)
