"""Recover locally visible carry prompts without model inference."""

from copy import deepcopy

import pytest

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world

MAP = """
#####################
#...................#
#A$...............E.#
#.B.................#
#.................C.#
#####################
"""


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from llm_causal_rollout import collect
    from llm_timing_observations import recover

    return collect, recover


def make_group(collect, seat="A"):
    spec, initial = parse_world(MAP)
    args = (spec, initial, CooperationConfig(), seat)
    row = dict(
        episode_id="fixture", terrain="open", seat=seat, layout_hash=layout_hash(spec, initial)
    )

    def select(prompt):
        return Choice(1 if 1 in prompt.labels else 0, -0.5)

    return args, collect(args, row, "fixture", select, len, lambda: None)


@pytest.fixture
def recorded(modules):
    collect, recover = modules
    args, group = make_group(collect)
    return args, group, recover


def test_recovered_prompts_follow_scheduled_ticks_and_masks(recorded):
    args, group, recover = recorded
    assert [state["tick"] for state in group["states"]] == [3, 8, 13]
    prompts = recover(args, group, len)
    assert [prompt.labels for prompt in prompts] == [(0, 1, 2, 3), (0, 1, 2, 3), (0, 1, 3)]
    assert len({prompt.text for prompt in prompts}) == 3


def test_no_eligible_joint_decision(modules):
    collect, recover = modules
    args, group = make_group(collect, "C")
    assert recover(args, group, len) == []


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("prompt_hash", "changed", "goal prompt"),
        ("labels", [0], "goal prompt"),
        ("event", "changed", "tick or event"),
        ("tick", 99, "tick or event"),
        ("label", True, "goal label"),
        ("log_probability", float("nan"), "goal replay"),
    ],
)
def test_rejects_changed_goal_record(recorded, field, value, error):
    args, group, recover = recorded
    group["baseline"]["goals"][0][field] = value
    with pytest.raises(ValueError, match=error):
        recover(args, group, len)


def test_rejects_missing_and_surplus_goal_records(recorded):
    args, group, recover = recorded
    duplicate = deepcopy(group)
    duplicate["baseline"]["goals"].append(duplicate["baseline"]["goals"][0])
    with pytest.raises(ValueError, match="goal replay"):
        recover(args, duplicate, len)
    group["baseline"]["goals"].clear()
    with pytest.raises(ValueError, match="missing baseline goal"):
        recover(args, group, len)


@pytest.mark.parametrize("field,value", [("checksum", "changed"), ("energy", -1), ("reward", 0)])
def test_rejects_changed_outcome(recorded, field, value):
    args, group, recover = recorded
    group["baseline"][field] = value
    with pytest.raises(ValueError, match="baseline trajectory"):
        recover(args, group, len)


@pytest.mark.parametrize("field,value", [("tick", 7), ("original", "N"), ("allowed", ["E", "W"])])
def test_rejects_drifted_opportunities(recorded, field, value):
    args, group, recover = recorded
    group["states"][0][field] = value
    with pytest.raises(ValueError, match="intervention opportunities"):
        recover(args, group, len)


def test_rejects_missing_opportunity_and_wrong_layout(recorded):
    args, group, recover = recorded
    group["states"].pop()
    with pytest.raises(ValueError, match="intervention opportunities"):
        recover(args, group, len)
    group["layout_hash"] = "wrong"
    with pytest.raises(ValueError, match="baseline identity"):
        recover(args, group, len)
