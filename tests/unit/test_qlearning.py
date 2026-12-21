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


def test_interrupted_save_preserves_checkpoint(tmp_path, monkeypatch):
    path = tmp_path / "checkpoint.json"
    QLearner(episodes=3).save(path)
    original = path.read_bytes()
    write = Path.write_text

    def interrupted(target, content, *args, **kwargs):
        write(target, content[:10], *args, **kwargs)
        raise OSError("disk write failed")

    monkeypatch.setattr(Path, "write_text", interrupted)
    import pytest

    with pytest.raises(OSError, match="disk write failed"):
        QLearner(episodes=4).save(path)
    assert path.read_bytes() == original
    assert QLearner.load(path).episodes == 3


def test_reject_incompatible_checkpoint_metadata(tmp_path):
    import json

    import pytest

    path = tmp_path / "checkpoint.json"
    QLearner().save(path)
    original = json.loads(path.read_text())
    for key, value in (("alpha", 0.5), ("gamma", 0.8), ("encoding", "other"), ("version", True)):
        path.write_text(json.dumps({**original, key: value}))
        with pytest.raises(ValueError, match="checkpoint"):
            QLearner.load(path)
    path.write_text(json.dumps({k: v for k, v in original.items() if k != "alpha"}))
    with pytest.raises(ValueError, match="checkpoint"):
        QLearner.load(path)


def test_failed_replace_preserves_checkpoint_and_cleans_temporary(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "checkpoint.json"
    QLearner(episodes=3).save(path)

    def failed_replace(*args):
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", failed_replace)
    with pytest.raises(OSError, match="replace failed"):
        QLearner(episodes=4).save(path)
    assert QLearner.load(path).episodes == 3
    assert list(tmp_path.iterdir()) == [path]


def test_checkpoint_does_not_clobber_existing_temp_file(tmp_path):
    sibling = tmp_path / "model.json.tmp"
    sibling.write_text("unrelated")
    QLearner().save(tmp_path / "model.json")
    assert sibling.read_text() == "unrelated"


def test_game_deadline_does_not_bootstrap(monkeypatch):
    from dataclasses import replace

    cfg = config()
    cfg = replace(cfg, rules=replace(cfg.rules, max_ticks=1))
    model = QLearner()
    done = []
    monkeypatch.setattr(model, "update", lambda obs, a, r, nxt, terminal: done.append(terminal))
    episode(cfg, model, 42, training=True)
    assert done == [True]


def test_checkpoint_rejects_invalid_payload_on_load_and_save(tmp_path):
    import json

    import pytest

    path = tmp_path / "model.json"
    QLearner().save(path)
    original = path.read_bytes()
    payload = json.loads(original)
    invalid = [
        ("seed", True),
        ("seed", "11"),
        ("seed", -1),
        ("seed", 1 << 63),
        ("episodes", -1),
        ("episodes", True),
        ("episodes", 1.5),
        ("scenario", []),
        ("table", []),
        ("table", {"state": []}),
        ("table", {"state": {"WAIT": float("nan")}}),
        ("table", {"state": {"WAIT": float("inf")}}),
        ("table", {"state": {"WAIT": True}}),
        ("table", {"state": {"WAIT": "1"}}),
        ("table", {"state": {"UNKNOWN": 1.0}}),
    ]
    for key, value in invalid:
        path.write_text(json.dumps({**payload, key: value}))
        with pytest.raises(ValueError, match="checkpoint"):
            QLearner.load(path)
        path.write_bytes(original)
        model = QLearner()
        setattr(model, key, value)
        with pytest.raises(ValueError, match="checkpoint"):
            model.save(path)
        assert path.read_bytes() == original
        assert list(tmp_path.iterdir()) == [path]
    for key in ("seed", "episodes", "table", "scenario"):
        path.write_text(json.dumps({k: v for k, v in payload.items() if k != key}))
        with pytest.raises(ValueError, match="checkpoint"):
            QLearner.load(path)


def test_all_checkpoint_versions_round_trip(tmp_path):
    for version in (1, 2, 3, 4):
        model = QLearner(seed=11, version=version, table={"state": {"WAIT": -2.5}})
        path = tmp_path / f"{version}.json"
        model.save(path)
        assert QLearner.load(path) == model
