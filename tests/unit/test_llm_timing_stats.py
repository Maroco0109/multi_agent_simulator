"""Synthetic tests for LLM-06.5 rewards, timing and validation without model calls."""

import json
from itertools import product

import pytest

from mas_sandbox.runner.cooperation_study import TERRAINS


@pytest.fixture
def timing(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_timing_stats

    return llm_timing_stats


def trajectory(name, reward):
    return dict(
        reward=reward,
        reason="DELIVERED" if reward else "INSUFFICIENT_AGENTS",
        checksum=name,
        ticks=20,
        sent=0,
        energy=10,
        goals=[],
    )


def state(group, tick, rewards, cycle, raw=None):
    baseline = group["baseline"]
    menu = list(rewards)
    fork = f"tick-{tick}"
    return dict(
        tick=tick,
        original="N",
        allowed=menu,
        fork=fork,
        cycle=cycle,
        raw=raw if raw is not None else cycle.copy(),
        branches=[
            (baseline if direction == "N" else trajectory(f"{fork}-{direction}", reward))
            | dict(tick=tick, command=direction, fork=fork, moved=True, blocked=False)
            for direction, reward in rewards.items()
        ],
    )


def panel(split="G", baseline=0):
    return [
        dict(
            episode_id=f"L6-{split}{i:03d}",
            terrain=terrain,
            seat=seat,
            layout_hash=f"world-{i}",
            version="fixed-fixture",
            baseline=trajectory(f"baseline-{i}", baseline),
            states=[],
        )
        for i, (terrain, seat, _) in enumerate(product(TERRAINS, "ABC", range(2)), 1)
    ]


def test_timing_threshold_uses_current_legal_probabilities_only(timing):
    review = timing.gate_test([0.55, 0.45, 0, 0], ["N", "E"])
    assert review[0] == pytest.approx(0.05)
    assert review[1] is True
    assert timing.gate_test([0.549999, 0.450001, 0, 0], ["N", "E"])[1] is False
    assert timing.gate_test([0.01, 0, 0.99, 0], ["N", "S"])[1] is True


def test_reward_decomposition_and_ceilings(timing):
    groups = panel()
    delay, abstain, fast, flat = groups[:4]
    delay["states"] = [
        state(delay, 5, {"N": 0, "E": 1}, [0.50, 0.50, 0, 0], [0.70, 0.30, 0, 0]),
        state(delay, 10, {"N": 0, "E": 1}, [0.20, 0.80, 0, 0]),
        state(delay, 15, {"N": 0, "E": 1}, [0.05, 0.95, 0, 0]),
    ]
    abstain["baseline"] = trajectory("success", 1)
    abstain["states"] = [state(abstain, 5, {"N": 1, "E": 0}, [0.50, 0.50, 0, 0])]
    fast["states"] = [state(fast, 5, {"N": 0, "E": 1}, [0.55, 0.45, 0, 0])]
    flat["states"] = [state(flat, 5, {"E": 0, "S": 0}, [0, 0.65, 0.35, 0])]
    result = timing.summarize(groups, "G")
    assert result == timing.summarize(list(reversed(groups)), "G")
    assert result == json.loads(json.dumps(result))
    assert result["policies"]["rule"] == pytest.approx(100 / 24)
    assert result["policies"]["first_cycle"] == pytest.approx(145 / 24)
    assert result["policies"]["first_raw"] == pytest.approx(125 / 24)
    assert result["policies"]["first_uniform"] == pytest.approx(150 / 24)
    assert result["policies"]["third_cycle"] == pytest.approx(195 / 24)
    assert result["policies"]["gate_cycle"] == pytest.approx(225 / 24)
    assert result["gate"]["selected"] == dict(first=2, second=1, third=0)
    assert result["gate"]["no_opportunity"] == 20
    assert result["gate"]["abstained_with_opportunities"] == 1
    assert result["gate"]["mixed_selected"] == 2
    assert result["gate"]["mixed_selection_rate"] == pytest.approx(2 / 5)
    assert result["mixed_by_ordinal"] == dict(first=3, second=1, third=1)
    assert result["decomposition"]["delayed_contribution_pp"] == pytest.approx(30 / 24)
    assert result["decomposition"]["abstention_contribution_pp"] == pytest.approx(50 / 24)
    assert result["gate_vs_first_cycle"]["gain_pp"] == pytest.approx(80 / 24)
    assert result["gate_vs_first_cycle"]["wins"] == 2
    assert result["gate_vs_first_cycle"]["ties"] == 22
    assert result["ceilings"] == pytest.approx(
        dict(
            first_best_direction=300 / 24,
            best_timing_cycle=240 / 24,
            best_timing_direction=300 / 24,
        )
    )
    first_mixed = result["mixed_states"][0]
    assert first_mixed["tick"] == 5
    assert first_mixed["successes"] == ["E"]
    assert first_mixed["raw"]["E"] == 0.30
    assert first_mixed["raw_argmax_reward"] == 0
    assert not first_mixed["gate_selected"]


def test_later_high_tv_cannot_override_the_first_crossing(timing):
    groups = panel()
    group = groups[0]
    group["states"] = [
        state(group, 5, {"N": 0, "E": 0}, [0.10, 0.90, 0, 0]),
        state(group, 10, {"N": 0, "E": 1}, [0.01, 0.99, 0, 0]),
    ]
    result = timing.summarize(groups, "G")
    layout = result["per_layout"][group["episode_id"]]
    assert layout["gate_tick"] == 5
    assert layout["policy_rewards"]["gate_cycle"] == 0
    assert layout["ceilings"]["first_best_direction"] == 0
    assert layout["ceilings"]["best_timing_cycle"] == 0.99
    assert layout["ceilings"]["best_timing_direction"] == 1


def test_rule_replacement_requires_both_paired_gains(timing):
    groups = panel()
    for group in groups:
        group["states"] = [
            state(group, 5, {"N": 0, "E": 1}, [0.5, 0.5, 0, 0]),
            state(group, 10, {"N": 0, "E": 1}, [0.1, 0.9, 0, 0]),
        ]
    result = timing.summarize(groups, "G")
    assert result["assessment"] == dict(timing_improves=True, replaces_rule=True)
    assert result["gate_vs_first_cycle"] == pytest.approx(
        dict(gain_pp=40, lower_pp=40, upper_pp=40, wins=24, ties=0, losses=0)
    )

    groups = panel(baseline=1)
    for group in groups:
        group["states"] = [
            state(group, 5, {"N": 1, "E": 0}, [0.5, 0.5, 0, 0]),
            state(group, 10, {"N": 1, "E": 0}, [0.9, 0.1, 0, 0]),
        ]
    result = timing.summarize(groups, "G")
    assert result["assessment"] == dict(timing_improves=True, replaces_rule=False)
    assert result["against_rule"]["gate_cycle"]["losses"] == 24
    assert result["ceilings"] == dict.fromkeys(result["ceilings"], 100)


def test_f_is_diagnostic_and_no_opportunities_count(timing):
    groups = panel("F", baseline=1)
    result = timing.summarize(groups, "F")
    assert result["assessment"] == dict(timing_improves=None, replaces_rule=None)
    assert result["policies"] == dict.fromkeys(result["policies"], 100)
    assert result["gate_vs_first_cycle"] == dict(
        gain_pp=0, lower_pp=0, upper_pp=0, wins=0, ties=24, losses=0
    )


@pytest.mark.parametrize(
    "values",
    [
        [0.5, 0.4, 0.1, 0],
        [0.5, 0.4, 0, 0],
        [0.5, float("nan"), 0, 0],
        [0.5, 0.5, 0],
        [True, 0, 0, 0],
    ],
)
def test_rejects_bad_masks_without_false_reward(timing, values):
    groups = panel()
    group = groups[0]
    group["states"] = [state(group, 5, {"N": 0, "E": 1}, [0.5, 0.5, 0, 0], raw=values)]
    with pytest.raises(ValueError, match="probabilities or mask"):
        timing.summarize(groups, "G")


def test_missing_or_duplicate_layouts_and_missing_direction_fail(timing):
    groups = panel()
    with pytest.raises(ValueError, match="expected all"):
        timing.summarize(groups[:-1], "G")
    with pytest.raises(ValueError, match="expected all"):
        timing.summarize(groups[:-1] + groups[:1], "G")
    with pytest.raises(ValueError, match="expected all"):
        timing.summarize(groups, "F")
    group = groups[0]
    group["states"] = [state(group, 5, {"N": 0, "E": 1}, [0.5, 0.5, 0, 0])]
    group["states"][0]["branches"].pop()
    with pytest.raises(ValueError, match="complete ordered menu"):
        timing.summarize(groups, "G")
