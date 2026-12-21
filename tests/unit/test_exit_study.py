from dataclasses import replace

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import build_observation, public_rules_from
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.exit_study import StudyLearner
from mas_sandbox.rl.qlearning import QLearner, episode, state_key, train
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world


def observation(target):
    cfg = layout(load_scenario_config(TINY), 0, target, 12)
    spec, state = generate_world(cfg, 42)
    agent = replace(state.agents[0], position=Position(3, 4))
    return build_observation(
        spec, replace(state, agents=(agent,)), spec.agent_ids[0], public_rules_from(spec, 10, 20)
    )


def test_exit_bit_distinguishes_only_current_tile():
    floor, on_exit, unseen = map(observation, (24, 23, 4))
    assert state_key(floor) == state_key(on_exit)
    assert state_key(floor, 3) == state_key(unseen, 3) == state_key(floor) + ",0"
    assert state_key(on_exit, 3) == state_key(on_exit) + ",1"
    assert state_key(floor, 1) == "3,4,30,0"


def test_study_records_real_experience_without_forcing_exit():
    obs = observation(23)
    model = StudyLearner(version=3)
    key = state_key(obs, 3)
    model.update(obs, Action.wait(), 1, obs, True)
    assert model.choose(obs, DeterministicRng(9), 0) == Action.wait()
    assert model.extracts[key] == 0
    assert model.stats["unseen_pairs"] == len(obs.legal_actions) - 1
    assert model.exits[key, "WAIT"] == 1
    model.update(obs, Action.extract(), 20, obs, True)
    assert model.extracts[key] == 1
    assert model.choose(obs, DeterministicRng(9), 0) == Action.extract()
    assert model.stats["unseen_states"] == 0


def test_exit_checkpoint_resume(tmp_path):
    cfg = load_scenario_config(TINY)
    full = QLearner(version=3)
    train(cfg, full, 20)
    split = QLearner(version=3)
    train(cfg, split, 10)
    path = tmp_path / "exit.json"
    split.save(path)
    resumed = QLearner.load(path)
    train(cfg, resumed, 10)
    assert resumed == full
    path.write_text(path.read_text().replace("-on-exit", ""))
    with pytest.raises(ValueError, match="checkpoint"):
        QLearner.load(path)


def test_exit_encoder_preserves_v2_deadline(monkeypatch):
    cfg = load_scenario_config(TINY)
    cfg = replace(cfg, rules=replace(cfg.rules, max_ticks=1))
    model = QLearner(version=3)
    done = []
    monkeypatch.setattr(model, "update", lambda obs, a, r, nxt, terminal: done.append(terminal))
    episode(cfg, model, 42, training=True)
    assert done == [True]
