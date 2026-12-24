"""The joint direction is resolved through real transport physics on a tiny map."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.core.models import Direction, TileType
from mas_sandbox.core.observation import AgentView
from mas_sandbox.policies.llm_carry import carry_prompt
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world


@pytest.fixture
def carry(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_carry_rollout

    return llm_carry_rollout


@pytest.fixture
def world():
    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    return (*parse_world(path.read_text()), CooperationConfig(), "A")


def select(prompt):
    return Choice(1 if 1 in prompt.labels else 0)


@pytest.fixture
def fork(world):
    frames, _ = simulate(*world, select, count_tokens=len)
    return frames[2]


def test_menu_is_symmetric_and_does_not_use_private_state(fork):
    a, b = fork.views["A"], fork.views["B"]
    prompt = carry_prompt(a)
    assert prompt == carry_prompt(b)
    assert prompt.labels == (0, 1, 2, 3)
    hidden = replace(a, energy=0, memory=(), messages_left=0, inbox=(), tick=999)
    assert carry_prompt(hidden) == prompt
    assert carry_prompt(replace(a, partner=None)) is None
    assert carry_prompt(replace(a, cargo=None)) is None
    assert carry_prompt(replace(a, peers=())) is None


def test_both_destinations_must_be_visible_free_and_walkable(fork):
    view = fork.views["A"]
    helper = next(p.position for p in view.peers if p.agent_id == view.partner)
    east = helper.moved(Direction.E)
    west = view.position.moved(Direction.W)
    blocked = replace(
        view,
        tiles=tuple(
            replace(t, tile=TileType.WALL) if t.position == east else t for t in view.tiles
        ),
        peers=(*view.peers, AgentView("C", west)),
    )
    assert carry_prompt(blocked).labels == (0, 2)
    north = view.position.moved(Direction.N)
    assert (
        carry_prompt(replace(blocked, tiles=tuple(t for t in blocked.tiles if t.position != north)))
        is None
    )


@pytest.mark.parametrize("other", ["RELEASE", "WAIT", Direction.N])
def test_no_override_when_pair_is_not_moving_together(carry, fork, other):
    decisions = dict(fork.decisions)
    decisions["B"] = replace(decisions["B"], command=other)
    before = decisions.copy()
    assert carry.joint_step(fork.views["A"], decisions, lambda _: pytest.fail()) is None
    assert decisions == before


def test_illegal_direction_never_reaches_physics(carry, fork):
    decisions = dict(fork.decisions)
    with pytest.raises(carry.TechnicalFailure):
        carry.joint_step(fork.views["A"], decisions, lambda _: dict(label=True))
    assert decisions == fork.decisions


def test_physical_motion_prefix_messages_and_cooldown(carry, world):
    baseline, _ = simulate(*world, select, count_tokens=len)
    frames, agent, actions = carry.simulate_carry(
        world, select, len, lambda p: dict(label=p.labels[0])
    )
    assert frames[:2] == list(baseline[:2])
    assert actions[0]["tick"] == 3 and actions[0]["moved"]
    assert actions[0]["original"] == "E" and actions[0]["command"] == "N"
    for seat in ("A", "B"):
        assert frames[2].decisions[seat] == replace(
            baseline[2].decisions[seat], command=Direction.N
        )
    assert frames[2].decisions["C"] == baseline[2].decisions["C"]
    assert frames[2].radio == baseline[2].radio
    assert frames[2].state.cargo == frames[1].state.cargo.moved(Direction.N)
    assert sum(agent.visits.values()) == sum("A" in f.views for f in frames)
    assert len(actions) <= 3
    assert all(b["tick"] - a["tick"] >= 5 for a, b in zip(actions, actions[1:], strict=False))


def test_unchanged_direction_matches_baseline_and_real_contention_is_blocked(carry, world):
    args = (*world[:3], "B")
    baseline, _ = simulate(*args, select, count_tokens=len)
    frames, _, actions = carry.simulate_carry(
        args, select, len, lambda p: dict(label=1 if 1 in p.labels else p.labels[0])
    )
    assert actions[0]["blocked"] and not actions[0]["moved"]
    assert frames[: actions[0]["tick"]] == list(baseline[: actions[0]["tick"]])


def test_no_intervention_replays_original_runner(carry, world):
    args = (*world[:3], "C")
    baseline, _ = simulate(*args, select, count_tokens=len)
    frames, _, actions = carry.simulate_carry(args, select, len, lambda p: pytest.fail())
    assert not actions
    assert frames == list(baseline)


def test_direction_only_training_and_no_step_on_all_ties(carry, monkeypatch):
    import llm_carry_pilot as pilot

    groups = [dict(episode_id=i, kind="tied") for i in range(24)]
    monkeypatch.setattr(pilot, "summarize", lambda _: dict(changed_and_moved=1))
    calls = []

    def update(model, group, monitor):
        calls.append(group["episode_id"])
        return dict(episode_id=group["episode_id"], step=1, delta=0.01, grad_norm=1)

    monkeypatch.setattr(pilot, "update", update)
    assert not pilot.analyze(groups, None, None)["signal"]
    assert not calls
    for group in groups[4:7]:
        group["kind"] = "mixed"
    assert pilot.analyze(groups, None, None)["signal"]
    assert calls == [4]


def test_retry_exhaustion_aborts_group(carry, monkeypatch):
    import llm_carry_pilot as pilot

    errors = []

    def fail(*args):
        raise carry.TechnicalFailure("timeout")

    monkeypatch.setattr(pilot, "collect", fail)
    with pytest.raises(carry.TechnicalFailure):
        pilot.checked_group(SimpleNamespace(), None, None, None, dict(episode_id="d"), {}, errors)
    assert [e["attempt"] for e in errors] == [1, 2]
