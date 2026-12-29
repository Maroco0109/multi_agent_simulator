"""Synthetic paired reward ranking with no simulator or model calls."""

import json

import pytest


@pytest.fixture
def proxy(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_sequence_proxy

    return llm_sequence_proxy


def trajectory(reward, progress=0, energy=0, blocks=0, terminal=False):
    return dict(
        reward=reward,
        window=dict(progress=progress, energy_used=energy, blocks=blocks, terminal=terminal),
    )


def layout(episode_id, *families, seat="A", terrain="default"):
    return dict(episode_id=episode_id, terrain=terrain, seat=seat, families=list(families))


def test_compares_only_nonterminal_discordant_siblings(proxy):
    case = layout(
        "L1",
        [
            trajectory(1, 3, -1, 1),
            trajectory(0, 2, 5, 0),
            trajectory(0, 3, -2, 1),
            trajectory(1, -99, 99, 99, terminal=True),
        ],
        [trajectory(0), trajectory(0, progress=99)],
        [trajectory(1)],
        [trajectory(1, terminal=True), trajectory(0)],
        [trajectory(1), trajectory(0, terminal=True)],
    )
    result = proxy.summarize([case])
    assert result["layouts"] == 1
    assert result["families"] == 5
    assert result["eligible_families"] == result["eligible_layouts"] == 1
    assert result["terminal_windows"] == 3
    assert result["discordant_pairs"] == 2
    assert result["status"] == "insufficient_layouts"
    assert result["progress_candidate"] is False
    assert result["metrics"] == dict(
        progress=dict(concordant=1, tied=1, reversed=0, rate=0.75, lower=0.75, upper=0.75),
        energy_used=dict(concordant=1, tied=0, reversed=1, rate=0.5, lower=0.5, upper=0.5),
        blocks=dict(concordant=0, tied=1, reversed=1, rate=0.25, lower=0.25, upper=0.25),
    )
    assert result == json.loads(json.dumps(result))


def test_rates_use_equal_family_and_layout_weights(proxy):
    # Four reversed pairs in one family count as much as one concordant pair in its sibling
    # family. The one eligible family in the other layout receives the same total weight.
    reversed_family = [
        trajectory(1, -2),
        trajectory(1, -1),
        trajectory(0, 0),
        trajectory(0, 1),
    ]
    concordant_family = [trajectory(1, 1), trajectory(0)]
    first = layout("L1", concordant_family, reversed_family)
    second = layout("L2", concordant_family, seat="B")
    third = layout("L3", [trajectory(1)], seat="C")
    result = proxy.summarize([first, second, third])
    assert result == proxy.summarize([third, second, first])
    assert result["discordant_pairs"] == 6
    assert result["per_layout"]["L1"]["metrics"]["progress"]["rate"] == 0.5
    assert result["per_layout"]["L3"]["metrics"]["progress"]["rate"] is None
    # The bootstrap keeps one eligible layout in each of the A and B strata.
    assert result["metrics"]["progress"] == dict(
        concordant=2, tied=0, reversed=4, rate=0.75, lower=0.75, upper=0.75
    )


def test_progress_candidate_requires_rate_limit_and_positive_interval(proxy):
    success = [trajectory(1, 2), trajectory(0, -1)]
    failure = [trajectory(1, -1), trajectory(0, 2)]
    examples = [layout(f"L{i}", success) for i in range(3)]
    high = proxy.summarize(examples)
    assert high["progress_candidate"] is True
    assert high["status"] == "threshold_met"
    assert high["metrics"]["energy_used"]["rate"] == 0.5

    uncertain = proxy.summarize(examples[:2] + [layout("L2", failure)])
    assert uncertain["metrics"]["progress"]["rate"] == pytest.approx(2 / 3)
    assert uncertain["metrics"]["progress"]["lower"] == pytest.approx(0.0)
    assert uncertain["metrics"]["progress"]["upper"] == pytest.approx(1.0)
    assert uncertain["progress_candidate"] is False
    assert uncertain["status"] == "below_threshold"

    # Every layout has the same rate and therefore a degenerate interval. A lower bound
    # above chance is insufficient when the rate misses the practical threshold.
    below_limit = [layout(f"L{i}", *([success] * 5 + [failure] * 4)) for i in range(3)]
    below = proxy.summarize(below_limit)
    assert below["metrics"]["progress"]["lower"] == pytest.approx(5 / 9)
    assert below["progress_candidate"] is False

    boundary = [layout(f"L{i}", *([success] * 3 + [failure] * 2)) for i in range(3)]
    assert proxy.summarize(boundary)["progress_candidate"] is True


@pytest.mark.parametrize(
    "layouts",
    [
        [],
        [layout("L1")],
        [layout("L1", [trajectory(1), trajectory(1)])],
        [layout("L1", [trajectory(1, terminal=True), trajectory(0)])],
        [layout("L1", [trajectory(1)], [trajectory(0)])],
    ],
)
def test_no_eligible_pairs_has_no_statistics(proxy, layouts):
    result = proxy.summarize(layouts)
    assert (
        result["eligible_layouts"] == result["eligible_families"] == result["discordant_pairs"] == 0
    )
    assert result["status"] == "no_discordant_pairs"
    assert result["progress_candidate"] is False
    for metric in result["metrics"].values():
        assert metric == dict(concordant=0, tied=0, reversed=0, rate=None, lower=None, upper=None)


@pytest.mark.parametrize(
    ("layouts", "error"),
    [
        ({}, "list of layouts"),
        ([layout("L1"), layout("L1")], "duplicate layout"),
        ([layout("")], "layout identity"),
        ([layout("L1", terrain="unknown")], "layout identity"),
        ([layout("L1", seat="D")], "layout identity"),
        ([layout("L1", {})], "list of sibling"),
        ([layout("L1", [trajectory(True)])], "delivery reward"),
        ([layout("L1", [trajectory(2)])], "delivery reward"),
        ([layout("L1", [trajectory(1, terminal=1)])], "reward window"),
        ([layout("L1", [trajectory(1, progress=1.0)])], "reward window"),
        ([layout("L1", [trajectory(1, blocks=-1)])], "reward window"),
        ([layout("L1", [dict(reward=1)])], "reward window"),
    ],
)
def test_rejects_malformed_input(proxy, layouts, error):
    with pytest.raises(ValueError, match=error):
        proxy.summarize(layouts)
