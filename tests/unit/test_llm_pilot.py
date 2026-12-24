"""Public tests use a tiny fixed world. No private split, MLX or model is needed."""

import json
import math
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_log import digest


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_pilot

    return llm_pilot


class Uniform:
    count_tokens = staticmethod(len)

    def draw(self, prompt, number):
        from llm_rloo import sample

        logits = [0.0] * 4
        label, logp, probs = sample(logits, prompt.labels, number)
        return dict(
            draw=number,
            label=label,
            labels=list(prompt.labels),
            log_probability=logp,
            probabilities=list(probs),
            logits=logits,
            tokens=list(prompt.text.encode()),
            prompt_hash=digest(prompt.text),
        )


@pytest.fixture
def play(pilot):
    from llm_rollout import rollout

    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    world = (*parse_world(path.read_text()), CooperationConfig(), "A")
    monitor = SimpleNamespace(sample=lambda: None)
    return lambda i, model: rollout(model, monitor, world, "test", i)


def test_shared_prefix_independent_draws_and_replay(play):
    from llm_rollout import classify

    branches = [play(i, Uniform()) for i in range(4)]
    assert classify(branches) in ("mixed", "tied")
    assert len({b["decisions"][0]["draw"] for b in branches}) == 4
    assert json.loads(json.dumps(branches[0])) == play(0, Uniform())
    for b in branches:
        assert b["reward"] == int(b["reason"] == "DELIVERED")
        assert 1 <= len(b["decisions"]) <= 3
        for d in b["decisions"]:
            assert d["commands"][str(d["label"])] == d["executed"]["command"]
    for field in ("tokens", "labels", "logits", "prompt_hash", "tick"):
        broken = deepcopy(branches)
        broken[1]["decisions"][0][field] = None
        with pytest.raises(ValueError, match="different initial"):
            classify(broken)
    with pytest.raises(ValueError, match="incomplete"):
        classify(branches[1:])
    branches[1]["fork"] = None
    with pytest.raises(ValueError, match="pre-decision"):
        classify(branches)


def test_no_choice_requires_identical_rollouts(pilot):
    from llm_rollout import classify

    branches = [dict(branch=i, seed=i, fork=None, decisions=[], checksum="x") for i in range(4)]
    assert classify(branches) == "no_choice"
    branches[-1]["checksum"] = "y"
    with pytest.raises(ValueError, match="no-choice"):
        classify(branches)


def test_timeout_cannot_be_used_as_a_loss(play, pilot):
    class Timeout(Uniform):
        def draw(self, prompt, number):
            raise TimeoutError

    with pytest.raises(pilot.TechnicalFailure, match="timeout"):
        play(0, Timeout())


def test_retry_uses_same_policy_and_never_ignores_repeated_failure(pilot, monkeypatch):
    attempts = []

    def fail(*args):
        attempts.append(args)
        raise pilot.TechnicalFailure("timeout")

    monkeypatch.setattr(pilot, "collect", fail)
    errors = []
    with pytest.raises(pilot.TechnicalFailure):
        pilot.run_group(
            SimpleNamespace(version="same"), None, None, {}, dict(episode_id="p"), errors
        )
    assert len(errors) == len(attempts) == 2
    assert attempts[0] == attempts[1]


@pytest.mark.parametrize("reward", [0, 1])
def test_zero_advantage_skips_optimizer_and_rejects_stale_policy(pilot, reward):
    model = SimpleNamespace(version="current", delta=lambda: 0)
    group = dict(version="current", branches=[dict(reward=reward)] * 4)
    assert pilot.update(model, group, None) == dict(step=0, grad_norm=0, loss=0, delta=0)
    group["version"] = "other"
    with pytest.raises(ValueError, match="stale"):
        pilot.update(model, group, None)


def test_drift_check_is_fail_closed(pilot):
    from llm_policy_gradient import check_logp

    assert check_logp(-0.001, 0.0) == 0.001
    for value in (-0.00101, math.nan, -math.inf):
        with pytest.raises(ValueError, match="off-policy"):
            check_logp(value, 0.0)


def test_pilot_gate_requires_signal_and_real_change(pilot):
    groups = [dict(episode_id=i, kind="mixed" if i < 3 else "tied") for i in range(24)]
    proof = dict(episode_id=0, step=1, grad_norm=2.0, delta=0.01)
    assert pilot.gate(groups, proof)
    assert not pilot.gate(groups, None)
    for key, value in (("episode_id", 1), ("step", 2), ("grad_norm", math.inf), ("delta", 0)):
        assert not pilot.gate(groups, {**proof, key: value})
    groups[2]["kind"] = "no_choice"
    assert not pilot.gate(groups, proof)
    with pytest.raises(ValueError, match="24 distinct"):
        pilot.gate(groups[:23], proof)
    with pytest.raises(ValueError, match="24 distinct"):
        pilot.gate([groups[1], *groups[1:]], proof)
