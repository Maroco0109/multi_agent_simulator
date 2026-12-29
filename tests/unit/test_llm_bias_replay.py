"""Verify carry replay against a small public synthetic transport scenario."""

from copy import deepcopy
from pathlib import Path

import pytest

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_log import digest, event


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_bias_replay

    return llm_bias_replay


@pytest.fixture
def example(replay):
    from llm_carry_rollout import prefix, simulate_carry

    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    args = (*parse_world(path.read_text()), CooperationConfig(), "A")

    def select(prompt):
        return Choice(1 if 1 in prompt.labels else 0)

    def choose(prompt):
        return dict(
            label=prompt.labels[0], labels=list(prompt.labels), prompt_hash=digest(prompt.text)
        )

    frames, agent, actions = simulate_carry(args, select, lambda _: 1, choose)
    assert actions
    chain = digest(("demo", "A"))
    fork = None
    for i, frame in enumerate(frames, 1):
        if i == actions[0]["tick"]:
            fork = prefix(chain, frame)
        chain = event(frame, i, "demo", chain)["checksum"]
    final = frames[-1]
    branch = dict(
        branch=0,
        goals=[
            dict(
                label=op.proposed,
                log_probability=op.log_probability,
                labels=list(op.labels),
                tick=op.tick,
                event=op.event,
            )
            for op in agent.opportunities
        ],
        decisions=actions,
        checksum=chain,
        fork=fork,
        ticks=len(frames),
        sent=final.radio.sent_count,
        energy=sum(a.energy for a in final.state.agents),
        reason=final.state.reason,
        reward=int(final.state.reason == "DELIVERED"),
    )
    return args, branch


def test_recover_verified_direction_observations(replay, example):
    from mas_sandbox.policies.llm_carry import carry_prompt

    args, branch = example
    recovered = replay.replay_branch(args, "demo", branch)
    assert len(recovered) == len(branch["decisions"])
    for case, decision in zip(recovered, branch["decisions"], strict=True):
        assert case["episode_id"] == "demo"
        assert case["branch"] == 0
        assert case["tick"] == decision["tick"] == case["view"].tick
        assert case["decision"] == decision
        assert digest(carry_prompt(case["view"]).text) == decision["prompt_hash"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("labels", [0]),
        ("prompt_hash", "bad"),
        ("tick", 200),
        ("command", "W"),
        ("moved", False),
    ],
)
def test_rejects_invalid_direction_record(replay, example, field, value):
    args, branch = example
    mutated = deepcopy(branch)
    mutated["decisions"][0][field] = value
    with pytest.raises(ValueError):
        replay.replay_branch(args, "demo", mutated)


@pytest.mark.parametrize(
    "field,value",
    [
        ("checksum", "bad"),
        ("fork", "bad"),
        ("ticks", 200),
        ("reason", "TIMEOUT"),
    ],
)
def test_rejects_invalid_trajectory(replay, example, field, value):
    args, branch = example
    mutated = deepcopy(branch)
    mutated[field] = value
    with pytest.raises(ValueError):
        replay.replay_branch(args, "demo", mutated)


def test_rejects_missing_observation(replay, example):
    args, branch = example
    mutated = deepcopy(branch)
    mutated["decisions"] = []
    with pytest.raises(ValueError, match="mask"):
        replay.replay_branch(args, "demo", mutated)


def test_rejects_tampered_source_before_loading_trajectory(replay, monkeypatch):
    monkeypatch.setattr(replay, "load_panel", lambda: dict.fromkeys(range(24)))
    monkeypatch.setattr(replay, "fingerprints", lambda *_: {})
    monkeypatch.setattr(replay, "read", lambda *_: pytest.fail("unverified input"))
    with pytest.raises(ValueError, match="fingerprint"):
        replay.observations()
