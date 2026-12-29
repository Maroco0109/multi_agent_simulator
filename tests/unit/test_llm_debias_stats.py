"""Validate the paired comparison and distinguish difference in reward from bias."""

from copy import deepcopy
from itertools import product
from math import log

import pytest

from mas_sandbox.runner.cooperation_study import TERRAINS


@pytest.fixture
def compare(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from llm_debias_stats import compare

    return compare


def trajectory(branch, episode, reward=0, decision=None):
    return dict(
        branch=branch,
        seed=branch + 1,
        reward=reward,
        reason="DELIVERED" if reward else "TIMEOUT",
        ticks=8,
        energy=25,
        sent=2,
        decisions=[decision] if decision else [],
        fork=f"fork-{episode}" if decision else None,
        checksum=f"state-{episode}",
    )


@pytest.fixture
def panels():
    result = {arm: [] for arm in ("raw", "cycle", "letters", "uniform")}
    for episode, (terrain, seat, index) in enumerate(product(TERRAINS, "ABC", range(2))):
        for arm, groups in result.items():
            branches = []
            for branch, draw in enumerate((0.1, 0.25, 0.4, 0.8)):
                if index:
                    branches.append(trajectory(branch, episode))
                    continue
                north = {"raw": 0.9, "cycle": 0.5, "uniform": 0.5, "letters": 0.2}[arm]
                probs = [north, 1 - north, 0, 0]
                label = int(draw >= north)
                selected = "NE"[label]
                decision = dict(
                    tick=3,
                    command=selected,
                    original="N",
                    moved=True,
                    blocked=False,
                    draw=draw,
                    label=label,
                    labels=[0, 1],
                    probabilities=probs,
                    log_probability=log(probs[label]),
                )
                reward = int(arm == "cycle" and label == 1)
                branches.append(trajectory(branch, episode, reward=reward, decision=decision))
            groups.append(
                dict(
                    episode_id=f"id-{episode}",
                    layout_hash=f"layout-{episode}",
                    terrain=terrain,
                    seat=seat,
                    version="m3",
                    baseline=trajectory(-1, episode),
                    branches=branches,
                    kind="no_choice" if index else "mixed" if arm == "cycle" else "tied",
                )
            )
    return result


def test_paired_metrics(compare, panels):
    result = compare(panels)
    assert result["paired"]["cycle_vs_raw"] == dict(
        gain_pp=12.5, lower_pp=700 / 96, upper_pp=1700 / 96, wins=12, ties=12, losses=0
    )
    assert result["paired"]["cycle_vs_uniform"] == result["paired"]["cycle_vs_raw"]
    assert result["paired"]["letters_vs_raw"] == dict(
        gain_pp=0, lower_pp=0, upper_pp=0, wins=0, ties=24, losses=0
    )
    raw, cycle, letters = (result["arms"][arm] for arm in ("raw", "cycle", "letters"))
    assert raw["first_step_tv_from_uniform_pp"] == pytest.approx(40)
    assert raw["first_step_tv_from_uniform_by_layout_pp"]["id-1"] is None
    assert raw["first_step_tv_from_uniform_by_layout_pp"]["id-0"] == pytest.approx(40)
    assert cycle["first_step_tv_from_uniform_pp"] == cycle["mean_tv_from_uniform_pp"] == 0
    assert letters["mean_tv_from_uniform_pp"] == pytest.approx(30)
    assert letters["mean_max_probability"] == pytest.approx(0.8)
    assert cycle["distinct_action_sequence_groups"] == 12
    assert raw["distinct_action_sequence_groups"] == 0
    assert cycle["action_counts"] == {"N": 36, "E": 12}
    assert cycle["groups"] == {"no_choice": 12, "tied": 0, "mixed": 12}
    assert compare({arm: groups[::-1] for arm, groups in panels.items()}) == result


@pytest.mark.parametrize(
    ("mutate", "error"),
    [
        (lambda p: p.pop("uniform"), "arms"),
        (lambda p: p["cycle"].pop(), "distinct"),
        (lambda p: p["cycle"][0].update(episode_id="other"), "episode ID"),
        (lambda p: p["cycle"][0].update(layout_hash="other"), "layout_hash"),
        (lambda p: p["cycle"][0].update(version="other"), "version"),
        (lambda p: p["cycle"][0]["baseline"].update(ticks=50), "baseline"),
        (lambda p: p["cycle"][0]["branches"][0].update(seed=999), "branch seed"),
        (lambda p: p["cycle"][0]["branches"][0].update(fork="other"), "physical fork"),
        (lambda p: p["cycle"][1]["branches"][0].update(checksum="other"), "no-choice replay"),
    ],
)
def test_unpaired_panel_rejected(compare, panels, mutate, error):
    invalid = deepcopy(panels)
    mutate(invalid)
    with pytest.raises(ValueError, match=error):
        compare(invalid)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("labels", [0, 2], "physical fork"),
        ("draw", 0.9, "unpaired first action draw"),
        ("log_probability", 0.0, "probabilities"),
        ("probabilities", [0.4, 0.5, 0, 0.1], "probabilities"),
        ("probabilities", [float("nan"), 0.5, 0, 0], "probabilities"),
        ("command", "E", "physical action"),
    ],
)
def test_invalid_first_action_rejected(compare, panels, field, value, error):
    panels["cycle"][0]["branches"][0]["decisions"][0][field] = value
    with pytest.raises(ValueError, match=error):
        compare(panels)


def test_first_draw_pairing_does_not_require_matching_later_visited_states(compare, panels):
    first = panels["cycle"][0]["branches"][0]["decisions"][0]
    second = first | {
        "tick": 6,
        "labels": [1, 3],
        "probabilities": [0, 0.5, 0, 0.5],
        "label": 3,
        "draw": 0.75,
        "command": "W",
    }
    panels["cycle"][0]["branches"][0]["decisions"].append(second)
    assert compare(panels)["arms"]["cycle"]["choices"] == 49
    second["draw"] = 0.25
    with pytest.raises(ValueError, match="draw does not match"):
        compare(panels)
