from pathlib import Path

from mas_sandbox.rl.qlearning import QLearner, episode, evaluate, train
from mas_sandbox.scenarios.config import load_scenario_config

ROOT = Path(__file__).resolve().parents[2]


def config():
    return load_scenario_config(ROOT / "configs/resource_race_tiny.toml")


def test_checkpoint_resume_is_exact(tmp_path):
    full = QLearner(seed=3)
    train(config(), full, 20)
    split = QLearner(seed=3)
    train(config(), split, 10)
    path = tmp_path / "checkpoint.json"
    split.save(path)
    split = QLearner.load(path)
    train(config(), split, 10)
    assert split == full
    assert evaluate(config(), split) == evaluate(config(), full)


def test_eval_does_not_train():
    learner = QLearner()
    episode(config(), learner, 3000)
    assert learner.episodes == 0
    assert not learner.table


def test_mask_and_terminal_target():
    from mas_sandbox.core.actions import Action
    from mas_sandbox.core.observation import build_observation, public_rules_from
    from mas_sandbox.core.rng import DeterministicRng
    from mas_sandbox.rl.qlearning import action_key, state_key
    from mas_sandbox.scenarios.resource_race import generate_world

    spec, state = generate_world(config(), 1000)
    obs = build_observation(spec, state, spec.agent_ids[0], public_rules_from(spec, 10, 20))
    model = QLearner()
    model.table[state_key(obs)] = {action_key(Action.extract()): 10000.0}
    action = model.choose(obs, DeterministicRng(1), 0)
    assert action in obs.legal_actions
    model.update(obs, action, 20, obs, True)
    assert model.table[state_key(obs)][action_key(action)] == 5


def test_reject_mismatched_resume():
    from dataclasses import replace

    import pytest

    learner = QLearner()
    train(config(), learner, 1)
    changed = replace(config(), rules=replace(config().rules, initial_energy=20))
    with pytest.raises(ValueError, match="configuration mismatch"):
        train(changed, learner, 1)
