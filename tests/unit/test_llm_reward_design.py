"""Distance signals, reward priority, and registration gates on public fixtures."""

from itertools import product

import pytest

from mas_sandbox.core.models import GridMap, Position, TileType


@pytest.fixture
def design(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_reward_design

    return llm_reward_design


def grid(text):
    cells = {"#": TileType.WALL, ".": TileType.EMPTY, "E": TileType.EXIT}
    rows = text.split("/")
    return GridMap(len(rows[0]), len(rows), tuple(tuple(cells[c] for c in row) for row in rows))


def outcome(*moves, ticks=7, progress=0):
    return dict(
        reward=0,
        ticks=ticks,
        window=dict(progress=progress),
        applied=[
            dict(tick=5 + i, command=d, blocked=blocked) for i, (d, blocked) in enumerate(moves)
        ],
    )


def test_away_from_exit_can_shorten_bfs_route(design):
    field = design.distances(grid("..#E/..#./...."))
    pos = Position(1, 0)
    assert field[pos] == (2, 6)
    result = design.measure(outcome(("S", False)), pos, field)
    assert result == dict(commands="S", manhattan=-1, bfs=1, terminal=False, reward=0)
    assert design.measure(outcome(("S", True)), pos, field)["bfs"] == 0
    with pytest.raises(ValueError, match="reachable"):
        design.measure(outcome(("E", False)), pos, field)


def test_only_last_command_marks_end_of_window(design):
    field = design.distances(grid("...E"))
    pos = Position(0, 0)
    one = design.measure(outcome(("E", False), ticks=6, progress=2), pos, field)
    assert not one["terminal"] and one["manhattan"] == 1
    two = design.measure(outcome(("E", False), ("E", False), ticks=6, progress=2), pos, field)
    assert two["terminal"] and two["bfs"] == 2
    with pytest.raises(ValueError, match="displacement"):
        design.measure(outcome(("E", False), ("E", False), progress=0), pos, field)
    with pytest.raises(ValueError, match="termination"):
        design.measure(outcome(("E", False), ticks=4), pos, field)


@pytest.mark.parametrize("k", [1, 2])
def test_success_always_outranks_failure_in_combination(design, k):
    for good, bad in product(range(-k, k + 1), repeat=2):
        assert design.mixed_score(1, good, k) - design.mixed_score(0, bad, k) >= 0.8
    with pytest.raises(ValueError, match="invalid"):
        design.mixed_score(0, k + 1, k)


def test_terminal_paths_only_contribute_to_bounds(design):
    family = [
        dict(terminal=terminal, reward=y, manhattan=m, bfs=b)
        for terminal, y, m, b in [(False, 1, -2, 2), (False, 0, 2, 0), (True, 0, 2, 2)]
    ]
    result = design.assess([dict(episode_id="a", terrain="open", seat="B", families=[family])], 2)
    assert result["ranking"]["discordant_pairs"] == 1
    assert result["ranking"]["metrics"]["bfs"]["rate"] == 1
    assert result["mixed"]["manhattan"]["comparable_pairs"] == 2
    assert result["mixed"]["manhattan"]["failures_with_bonus"] == 2
    assert result["mixed"]["manhattan"]["minimum_margin"] == pytest.approx(0.8)
    assert len(result["mixed"]["manhattan"]["strict_examples"]) == 1
    assert not result["mixed"]["bfs"]["strict_examples"]
    assert not design.decision(result["ranking"])["manhattan_supported"]


def test_coverage_interval_and_leave_one_out_are_required(design):
    from llm_reward_metrics import summarize

    from mas_sandbox.runner.cooperation_study import TERRAINS

    family = [dict(reward=y, terminal=False, manhattan=y, bfs=y) for y in (0, 1)]
    rows = [
        dict(episode_id=str(i), terrain=TERRAINS[i % 4], seat="A", families=[family])
        for i in range(12)
    ]
    stats = summarize(rows)
    assert design.decision(stats) == dict(
        sufficient_coverage=True, manhattan_supported=True, bfs_replacement=False
    )
    stats["metrics"]["bfs_minus_manhattan"]["lower"] = 0.01
    assert design.decision(stats)["bfs_replacement"]
    for k in ("lower", "loo_min", "rate"):
        metric = stats["metrics"]["manhattan"]
        metric[k] = 0.5
        assert not design.decision(stats)["manhattan_supported"]
        metric[k] = 1.0
    stats["per_terrain"][TERRAINS[0]]["eligible_layouts"] = 1
    assert not design.decision(stats)["sufficient_coverage"]
    assert not design.decision(summarize([]))["manhattan_supported"]
