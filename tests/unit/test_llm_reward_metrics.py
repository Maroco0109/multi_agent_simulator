"""Check the ranking estimands and coverage on synthetic sibling branches."""

import json

import pytest


@pytest.fixture
def metrics(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_reward_metrics

    return llm_reward_metrics


def branch(reward, manhattan=0, bfs=0, terminal=False):
    return dict(reward=reward, manhattan=manhattan, bfs=bfs, terminal=terminal)


def layout(episode_id, *families, terrain="default", seat="A"):
    return dict(episode_id=episode_id, terrain=terrain, seat=seat, families=list(families))


def test_terminal_filter_and_paired_wins_ties_reversals(metrics):
    case = layout(
        "A",
        [
            branch(1, 3, 1),
            branch(0, 2, 2),
            branch(0, 3, 0),
            branch(1, -20, -20, terminal=True),
            branch(0, 20, 20, terminal=True),
        ],
        [branch(1)],
        [branch(0)],
        [branch(1, terminal=True), branch(0)],
    )
    result = metrics.summarize([case])
    assert result == json.loads(json.dumps(result))
    assert (result["families"], result["eligible_families"], result["terminal_branches"]) == (
        4,
        1,
        3,
    )
    assert result["discordant_pairs"] == 2
    assert result["metrics"]["manhattan"] == dict(
        concordant=1,
        tied=1,
        reversed=0,
        strict_counterexample_families=0,
        top_tie_families=1,
        strict_counterexample_layouts=0,
        rate=0.75,
        lower=0.75,
        upper=0.75,
        loo_min=None,
        loo_max=None,
    )
    assert result["metrics"]["bfs"] == dict(
        concordant=1,
        tied=0,
        reversed=1,
        strict_counterexample_families=1,
        top_tie_families=0,
        strict_counterexample_layouts=1,
        rate=0.5,
        lower=0.5,
        upper=0.5,
        loo_min=None,
        loo_max=None,
    )
    assert result["metrics"]["bfs_minus_manhattan"]["rate"] == -0.25


def test_cluster_resampling_and_equal_family_and_layout_weights(metrics):
    many_pairs = [branch(1, 0, 2), branch(1, -1, 3), branch(0, 1, 0), branch(0, 2, 1)]
    one_pair = [branch(1, 1, 1), branch(0)]
    examples = [
        layout("A", many_pairs, one_pair),
        layout("B", one_pair, terrain="rooms", seat="C"),
        layout("C", [branch(0)], terrain="rooms"),
    ]
    result = metrics.summarize(examples)
    assert result == metrics.summarize(list(reversed(examples)))
    assert result["discordant_pairs"] == 6
    assert result["eligible_layouts"] == 2
    manhattan = result["metrics"]["manhattan"]
    assert manhattan["rate"] == 0.75
    assert manhattan["concordant"] == 2 and manhattan["reversed"] == 4
    assert (manhattan["lower"], manhattan["upper"]) == (0.5, 1.0)
    assert (manhattan["loo_min"], manhattan["loo_max"]) == (0.5, 1.0)
    assert result["metrics"]["bfs_minus_manhattan"] == dict(
        rate=0.25,
        lower=0.0,
        upper=0.5,
        loo_min=0.0,
        loo_max=0.5,
    )
    assert result["per_terrain"]["rooms"] == dict(
        layouts=2,
        eligible_layouts=1,
        rates=dict(manhattan=1.0, bfs=1.0, bfs_minus_manhattan=0.0),
    )


def test_counterexample_groups_and_layouts_count_once(metrics):
    adverse = [branch(1, 0, 0), branch(1, 2, 2), branch(0, 1, 2), branch(0, 3, 1)]
    tied = [branch(1), branch(0)]
    result = metrics.summarize([layout("A", adverse, adverse, tied), layout("B", tied)])
    manhattan, bfs = (result["metrics"][proxy] for proxy in ("manhattan", "bfs"))
    assert manhattan["strict_counterexample_families"] == 2
    assert manhattan["strict_counterexample_layouts"] == 1
    assert manhattan["top_tie_families"] == 2
    assert bfs["strict_counterexample_families"] == 0
    assert bfs["strict_counterexample_layouts"] == 0
    assert bfs["top_tie_families"] == 4


def test_all_ties_and_identical_scores(metrics):
    tied = [branch(1), branch(0)]
    matching = [branch(1, 1, 1), branch(0)]
    former = metrics.summarize([layout("A", tied), layout("B", tied)])
    assert former["metrics"]["manhattan"]["rate"] == 0.5
    latter = metrics.summarize([layout("A", matching), layout("B", tied)])
    assert latter["metrics"]["manhattan"]["lower"] == 0.5
    assert latter["metrics"]["bfs_minus_manhattan"] == dict.fromkeys(
        ("rate", "lower", "upper", "loo_min", "loo_max"), 0.0
    )


@pytest.mark.parametrize(
    "examples",
    [
        [],
        [layout("A")],
        [layout("A", [branch(1)], [branch(0)])],
        [layout("A", [branch(1, terminal=True), branch(0)])],
    ],
)
def test_no_data_is_explicit(metrics, examples):
    result = metrics.summarize(examples)
    assert (
        result["eligible_layouts"] == result["eligible_families"] == result["discordant_pairs"] == 0
    )
    for field in ("rate", "lower", "upper", "loo_min", "loo_max"):
        assert all(value[field] is None for value in result["metrics"].values())


@pytest.mark.parametrize(
    ("examples", "error"),
    [
        ({}, "list of layouts"),
        ([None], "layout record"),
        ([layout("A"), layout("A")], "duplicate layout ID"),
        ([layout("")], "layout identity"),
        ([layout("A", seat="Z")], "layout identity"),
        ([layout("A", terrain="unknown")], "layout identity"),
        ([layout("A", {})], "list of sibling branches"),
        ([layout("A", [None])], "branch record"),
        ([layout("A", [branch(True)])], "delivery reward"),
        ([layout("A", [branch(2)])], "delivery reward"),
        ([layout("A", [branch(1, terminal=1)])], "distance measurement"),
        ([layout("A", [branch(1, bfs=None)])], "distance measurement"),
        ([layout("A", [branch(1, manhattan=True)])], "distance measurement"),
    ],
)
def test_invalid_input(metrics, examples, error):
    with pytest.raises(ValueError, match=error):
        metrics.summarize(examples)
