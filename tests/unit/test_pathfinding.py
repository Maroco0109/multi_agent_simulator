"""F06 인수 테스트 T-F06-01: BFS(DD-01·25)."""

from collections.abc import Callable, Sequence

import pytest

from mas_sandbox.core.models import Position
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.pathfinding import bfs_path, bfs_tree

P = Position


def passable_from(rows: Sequence[str]) -> Callable[[Position], bool]:
    """`#`은 벽, 나머지는 통과 가능. 맵 밖은 통과 불가."""
    cells = frozenset(P(x, y) for y, row in enumerate(rows) for x, c in enumerate(row) if c != "#")
    return cells.__contains__


def assert_valid_path(
    path: Sequence[Position], passable: Callable[[Position], bool], start: Position
) -> None:
    assert path[0] == start
    for a, b in zip(path, path[1:], strict=False):
        assert abs(a.x - b.x) + abs(a.y - b.y) == 1
        assert passable(b)
    assert len(set(path)) == len(path)


def test_detour_around_wall_matches_hand_count() -> None:
    """벽 기둥(x=2, y=0..2)을 아래로 돌아간다. 오른쪽 2 + 아래 3 + 오른쪽 1 + 위 1 = 7칸 이동."""
    rows = [
        "..#..",
        "..#..",
        "..#..",
        ".....",
    ]
    passable = passable_from(rows)
    path = bfs_path(passable, P(0, 0), [P(3, 2)])

    assert path is not None
    assert len(path) - 1 == 7
    assert path[-1] == P(3, 2)
    assert_valid_path(path, passable, P(0, 0))
    assert P(2, 3) in path  # 기둥 아래로만 지날 수 있다


def test_open_grid_path_follows_nesw_order_and_first_parent() -> None:
    """열린 3×3에서 (0,0)→(2,2). N·E·S·W 순 확장과 '먼저 발견한 부모 유지'로 손으로 따라간 경로.

    (1,1)은 (1,0)에서, (2,1)은 (2,0)에서 먼저 발견되므로 경로는 위 가장자리를 따라간다.
    """
    passable = passable_from(["...", "...", "..."])

    assert bfs_path(passable, P(0, 0), [P(2, 2)]) == [P(0, 0), P(1, 0), P(2, 0), P(2, 1), P(2, 2)]
    # 반대 방향은 N이 먼저라 위로 먼저 간다.
    assert bfs_path(passable, P(2, 2), [P(0, 0)]) == [P(2, 2), P(2, 1), P(2, 0), P(1, 0), P(0, 0)]


def test_enclosed_goal_is_none() -> None:
    rows = [
        ".....",
        ".###.",
        ".#.#.",
        ".###.",
        ".....",
    ]

    assert bfs_path(passable_from(rows), P(0, 0), [P(2, 2)]) is None


def test_goal_on_wall_or_outside_is_none() -> None:
    passable = passable_from(["...", ".#.", "..."])

    assert bfs_path(passable, P(0, 0), [P(1, 1)]) is None
    assert bfs_path(passable, P(0, 0), [P(5, 5)]) is None
    assert bfs_path(passable, P(0, 0), []) is None


def test_start_is_goal() -> None:
    passable = passable_from(["...", "...", "..."])

    assert bfs_path(passable, P(1, 1), [P(1, 1)]) == [P(1, 1)]
    # 다른 목표가 함께 있어도 거리 0이 가장 가깝다.
    assert bfs_path(passable, P(1, 1), [P(0, 0), P(1, 1)]) == [P(1, 1)]


def test_start_need_not_be_passable() -> None:
    """정책은 자기 칸에서 출발한다. 시작 칸이 passable 집합에 없어도 탐색은 시작된다."""
    path = bfs_path(lambda p: p in {P(1, 0), P(2, 0)}, P(0, 0), [P(2, 0)])

    assert path == [P(0, 0), P(1, 0), P(2, 0)]


def test_equal_distance_picks_smallest_yx_not_discovery_order() -> None:
    """(2,2)에서 거리 2인 (3,1)과 (1,1). BFS는 (3,1)을 먼저 찾지만 (y, x)가 작은 (1,1)을 고른다."""
    passable = passable_from(["....."] * 5)
    tree = bfs_tree(passable, P(2, 2))
    discovered = [p for p in tree.distance if tree.distance[p] == 2]
    assert discovered.index(P(3, 1)) < discovered.index(P(1, 1))  # 전제: 발견 순서는 반대

    path = bfs_path(passable, P(2, 2), [P(3, 1), P(1, 1)])

    assert path is not None
    assert path[-1] == P(1, 1)
    assert len(path) - 1 == 2


@pytest.mark.parametrize(
    ("goals", "expected"),
    [
        ([P(4, 2), P(2, 4)], P(4, 2)),  # (y, x) = (2, 4) < (4, 2)
        ([P(2, 4), P(0, 2), P(4, 2)], P(0, 2)),  # (2, 0)이 가장 작다
        ([P(2, 0), P(4, 4)], P(2, 0)),  # 거리가 먼저다: 2 < 4
    ],
)
def test_nearest_order_is_distance_then_yx(goals: list[Position], expected: Position) -> None:
    passable = passable_from(["....."] * 5)

    path = bfs_path(passable, P(2, 2), goals)

    assert path is not None
    assert path[-1] == expected


def test_nearer_goal_wins_even_if_yx_larger() -> None:
    passable = passable_from(["....."] * 5)

    path = bfs_path(passable, P(0, 4), [P(0, 0), P(1, 4)])

    assert path == [P(0, 4), P(1, 4)]


def test_same_input_same_path_100_times() -> None:
    """목표 입력 순서를 100번 섞어도 같은 경로가 나온다."""
    rows = [
        "........",
        ".##.###.",
        "...#....",
        ".#...##.",
        "........",
    ]
    passable = passable_from(rows)
    goals = [P(7, 0), P(4, 2), P(0, 4), P(7, 4), P(2, 2)]
    rng = DeterministicRng(6)
    first = bfs_path(passable, P(5, 2), goals)
    assert first is not None

    for _ in range(100):
        shuffled = rng.shuffle(goals)
        assert bfs_path(passable, P(5, 2), shuffled) == first
        assert bfs_path(passable, P(5, 2), frozenset(shuffled)) == first


def test_tree_path_to_matches_bfs_path_for_every_cell() -> None:
    """Greedy가 쓰는 `bfs_tree` 한 번의 결과가 칸마다 `bfs_path`와 같다."""
    rows = [
        "......",
        ".#.##.",
        ".#....",
        "...#..",
    ]
    passable = passable_from(rows)
    tree = bfs_tree(passable, P(0, 0))

    cells = [P(x, y) for y in range(4) for x in range(6) if passable(P(x, y))]
    assert set(tree.distance) == set(cells)  # 모두 연결되어 있다
    for cell in cells:
        path = tree.path_to(cell)
        assert path == bfs_path(passable, P(0, 0), [cell])
        assert path is not None
        assert len(path) - 1 == tree.distance[cell]
        assert_valid_path(path, passable, P(0, 0))


def test_distances_are_shortest() -> None:
    """작은 맵에서 BFS 거리가 모든 경로를 늘려 가며 구한 최단 거리(벨만-포드식 완화)와 같다."""
    rows = [
        ".....#.",
        ".###...",
        "...#.#.",
        "#.....#",
    ]
    passable = passable_from(rows)
    cells = [P(x, y) for y in range(4) for x in range(7) if passable(P(x, y))]
    start = P(0, 0)
    best = {c: (0 if c == start else 10**9) for c in cells}
    for _ in range(len(cells)):
        for c in cells:
            for n in cells:
                if abs(c.x - n.x) + abs(c.y - n.y) == 1:
                    best[n] = min(best[n], best[c] + 1)

    tree = bfs_tree(passable, start)

    assert {c: d for c, d in best.items() if d < 10**9} == dict(tree.distance)
