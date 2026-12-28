from itertools import product

import pytest

from mas_sandbox.runner.cooperation_study import TERRAINS


@pytest.fixture
def summarize(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from llm_causal_stats import summarize

    return summarize


def trajectory(checksum, reward=0):
    return dict(
        reward=reward,
        reason="DELIVERED" if reward else "INSUFFICIENT_AGENTS",
        checksum=checksum,
        ticks=20,
        sent=2,
        energy=31,
        goals=[],
    )


def state(baseline, rewards, *, tick=5, original="N"):
    fork = f"at-{tick}"
    branches = []
    for command, reward in rewards.items():
        record = baseline if command == original else trajectory(f"{command}-{tick}", reward)
        branches.append(
            record
            | dict(
                command=command, tick=tick, fork=fork, moved=command != "W", blocked=command == "W"
            )
        )
    return dict(tick=tick, fork=fork, original=original, allowed=list(rewards), branches=branches)


@pytest.fixture
def groups():
    return [
        dict(
            episode_id=f"L6-F{i:03d}",
            terrain=terrain,
            seat=seat,
            layout_hash=f"world-{i}",
            version="fixed-fixture",
            baseline=trajectory(f"baseline-{i}"),
            states=[],
        )
        for i, (terrain, seat, _) in enumerate(product(TERRAINS, "ABC", range(2)), 1)
    ]


def test_no_opportunities_stay_in_denominator(summarize, groups):
    groups[2]["baseline"] = trajectory("delivered-baseline", 1)
    result = summarize(groups)
    assert result["no_choice_layouts"] == 24
    assert result["baseline_delivered"] == 1
    assert result["mixed_layout_fraction"] == 0
    assert result["mixed_state_fraction"] is None
    assert not result["signal"]
    assert result["per_layout"]["L6-F003"]["uniform_expected"] == 1
    assert result["paired"] == dict(gain_pp=0, lower_pp=0, upper_pp=0, wins=0, ties=24, losses=0)


def test_mixed_rewards_use_layout_as_unit_and_preserve_changed_blocking(summarize, groups):
    for group in groups[:3]:
        group["states"].append(state(group["baseline"], {"N": 0, "E": 1, "W": 0}))
    groups[0]["states"].append(state(groups[0]["baseline"], {"N": 0, "E": 0}, tick=10))
    group = groups[-1]
    group["baseline"] = trajectory("completed", 1)
    group["states"].append(state(group["baseline"], {"N": 1, "E": 1}))
    result = summarize(groups)
    assert result == summarize(list(reversed(groups)))
    assert result["states"] == 5
    assert result["mixed_state_fraction"] == pytest.approx(3 / 5)
    assert result["mixed_layout_fraction"] == pytest.approx(3 / 24)
    assert result["signal"]
    assert result["state_outcomes"] == dict(all_failed=1, all_delivered=1, mixed=3)
    assert result["by_direction"]["W"]["moved"] == 0
    assert result["by_direction"]["W"]["blocked"] == 3
    assert result["by_direction"]["W"]["outcomes"]["INSUFFICIENT_AGENTS"] == 3
    assert result["by_direction"]["E"]["mean_energy"] == 31
    assert result["per_layout"]["L6-F001"]["uniform_expected"] == pytest.approx(1 / 6)
    assert result["paired"]["gain_pp"] == pytest.approx(100 * (1 / 6 + 2 / 3) / 24)
    assert result["paired"]["lower_pp"] <= result["paired"]["gain_pp"]
    assert result["paired"]["upper_pp"] >= result["paired"]["gain_pp"]
    assert result["paired"]["wins"] == 3
    assert result["paired"]["ties"] == 21
    assert result["oracle_upper_gain_pp"] == pytest.approx(100 * 2.5 / 24)


def test_original_outside_menu_is_kept_as_separate_control(summarize, groups):
    group = groups[0]
    group["baseline"] = trajectory("completed", 1)
    group["states"].append(state(group["baseline"], {"E": 0, "S": 1}, original="N"))
    result = summarize(groups)
    assert result["mixed_layouts"] == 1 and not result["signal"]
    assert result["paired"]["losses"] == 1
    assert result["paired"]["gain_pp"] == pytest.approx(-50 / 24)
    assert result["oracle_upper_gain_pp"] == 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda g, s: g.pop(), "identities"),
        (lambda g, s: g[0].update(episode_id="L6-F999"), "identities"),
        (lambda g, s: g[0].update(layout_hash=g[1]["layout_hash"]), "identities"),
        (lambda g, s: g[0].update(version="other-policy"), "frozen policy"),
        (lambda g, s: g[0].update(seat="X"), "terrain and seat"),
        (lambda g, s: s["branches"].pop(), "complete ordered menu"),
        (lambda g, s: s["branches"].reverse(), "complete ordered menu"),
        (lambda g, s: s["allowed"].append("E"), "menu or fork"),
        (lambda g, s: s.update(tick=True), "intervention tick"),
        (lambda g, s: s["branches"][1].update(tick=6), "unpaired branch"),
        (lambda g, s: s["branches"][1].update(fork="other"), "unpaired branch"),
        (lambda g, s: s["branches"][0].update(checksum="other"), "did not reproduce"),
        (lambda g, s: s["branches"][1].update(reward=False), "invalid trajectory reward"),
        (lambda g, s: s["branches"][1].update(reason="ERROR"), "invalid trajectory reward"),
        (lambda g, s: s["branches"][1].update(blocked=True), "inconsistent physical"),
    ],
    ids=[
        "missing-layout",
        "unexpected-id",
        "duplicate-world",
        "version-drift",
        "bad-stratum",
        "missing-direction",
        "wrong-order",
        "duplicate-direction",
        "invalid-tick",
        "branch-tick-drift",
        "fork-drift",
        "baseline-drift",
        "boolean-reward",
        "unknown-outcome",
        "blocked-and-moved",
    ],
)
def test_rejects_invalid_panel_or_branch(summarize, groups, change, message):
    group = groups[0]
    intervention = state(group["baseline"], {"N": 0, "E": 1})
    group["states"].append(intervention)
    change(groups, intervention)
    with pytest.raises(ValueError, match=message):
        summarize(groups)


def test_checks_intervention_spacing_and_limit(summarize, groups):
    group = groups[0]
    baseline = group["baseline"]
    group["states"] = [state(baseline, {"N": 0, "E": 1}, tick=tick) for tick in (5, 9)]
    with pytest.raises(ValueError, match="spaced"):
        summarize(groups)
    group["states"] = [state(baseline, {"N": 0, "E": 1}, tick=tick) for tick in (5, 10, 15, 20)]
    with pytest.raises(ValueError, match="too many"):
        summarize(groups)
