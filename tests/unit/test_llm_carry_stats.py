"""Paired analysis of the carry-direction pilot on synthetic records."""

from copy import deepcopy
from itertools import product

import pytest

from mas_sandbox.runner.cooperation_study import TERRAINS


@pytest.fixture
def summarize(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from llm_carry_stats import summarize

    return summarize


def trajectory(branch, reward, decisions=None):
    return dict(
        branch=branch,
        reward=reward,
        reason="DELIVERED" if reward else "TIMEOUT",
        ticks=10,
        energy=50,
        sent=3,
        decisions=decisions or [],
    )


def decision(command, moved, blocked=False):
    return dict(tick=3, original="N", command=command, moved=moved, blocked=blocked)


@pytest.fixture
def groups():
    result = []
    for i, (terrain, seat, _) in enumerate(product(TERRAINS, "ABC", range(2))):
        row = dict(
            episode_id=f"test-{i:02d}",
            layout_hash=f"layout-{i}",
            terrain=terrain,
            seat=seat,
            kind="no_choice",
            baseline=trajectory(-1, 0),
            branches=[trajectory(j, 0) for j in range(4)],
        )
        result.append(row)
    return result


def test_no_choice_groups_kept_in_denominator(summarize, groups):
    result = summarize(groups)
    assert result["groups"] == dict(no_choice=24, tied=0, mixed=0)
    assert result["layouts"] == 24
    assert result["branches"] == 96
    assert result["paired"] == dict(gain_pp=0, lower_pp=0, upper_pp=0, wins=0, ties=24, losses=0)
    assert result["baseline"] == result["experimental"] | {"outcomes": {"TIMEOUT": 24}}
    assert result["choices"] == result["moved"] == result["changed_and_moved"] == 0


def test_mixed_groups_pair_by_layout_and_track_command_effect(summarize, groups):
    for i, group in enumerate(groups):
        if i % 2:
            continue
        group["kind"] = "mixed"
        group["branches"] = [
            trajectory(0, 1, [decision("N", True)]),
            trajectory(1, 0, [decision("E", True)]),
            trajectory(2, 0, [decision("W", False, blocked=True)]),
            trajectory(3, 0, [decision("N", True)]),
        ]
    result = summarize(groups)
    assert result["groups"] == dict(no_choice=12, tied=0, mixed=12)
    assert result["delivered"] == 12
    assert result["baseline_delivered"] == 0
    assert result["choices"] == 48
    assert result["changed"] == 24
    assert result["moved"] == 36
    assert result["changed_and_moved"] == result["blocked"] == 12
    assert result["differing_command_groups"] == result["differing_moved_command_groups"] == 12
    assert result["paired"]["gain_pp"] == 12.5
    assert result["paired"]["wins"] == result["paired"]["ties"] == 12
    assert result["paired"]["losses"] == 0
    assert result["paired"]["lower_pp"] < 12.5 < result["paired"]["upper_pp"]
    assert summarize(groups[::-1]) == result


def test_constant_loss_has_exact_bootstrap_interval(summarize, groups):
    for group in groups:
        group["kind"] = "tied"
        group["baseline"] = trajectory(-1, 1)
        group["branches"] = [trajectory(i, 0, [decision("N", False)]) for i in range(4)]
    result = summarize(groups)
    assert result["paired"] == dict(
        gain_pp=-100, lower_pp=-100, upper_pp=-100, wins=0, ties=0, losses=24
    )
    assert result["baseline_delivered"] == 24
    assert result["delivered"] == 0


@pytest.mark.parametrize("field", ["episode_id", "layout_hash"])
def test_duplicate_identity_rejected(summarize, groups, field):
    groups[1][field] = groups[0][field]
    with pytest.raises(ValueError, match="distinct"):
        summarize(groups)


def test_bad_strata_and_partial_panel_rejected(summarize, groups):
    with pytest.raises(ValueError, match="distinct"):
        summarize(groups[:23])
    groups[0]["seat"] = "B"
    with pytest.raises(ValueError, match="terrain and seat"):
        summarize(groups)


def test_invalid_rollout_or_group_rejected(summarize, groups):
    invalid = deepcopy(groups)
    invalid[0]["branches"].pop()
    with pytest.raises(ValueError, match="four branches"):
        summarize(invalid)
    invalid = deepcopy(groups)
    invalid[0]["branches"][0]["branch"] = 1
    with pytest.raises(ValueError, match="identity"):
        summarize(invalid)
    invalid = deepcopy(groups)
    invalid[0]["branches"][0]["reward"] = 1
    with pytest.raises(ValueError, match="reward"):
        summarize(invalid)
    invalid = deepcopy(groups)
    invalid[0]["kind"] = "mixed"
    with pytest.raises(ValueError, match="classification"):
        summarize(invalid)
    invalid = deepcopy(groups)
    invalid[0]["branches"][0]["decisions"] = [decision("N", True)]
    with pytest.raises(ValueError, match="first decision"):
        summarize(invalid)


def test_inconsistent_no_choice_rejected(summarize, groups):
    groups[0]["baseline"] = trajectory(-1, 1)
    with pytest.raises(ValueError, match="no-choice reward"):
        summarize(groups)
