"""격자 BFS(F06, DD-01·14·25).

- 이웃은 4방향이고 `Direction` 정의 순서(N, E, S, W)로 확장한다(DD-01).
- 한 칸의 부모는 처음 발견했을 때 정하고 바꾸지 않는다. 그래서 같은 길이의 경로가 여럿이어도
  항상 같은 경로가 나온다.
- 같은 거리의 목표가 여럿이면 `(y, x)`가 가장 작은 것을 고른다(DD-25). BFS 발견 순서에 맡기지
  않는다.

`passable`은 유한한 칸 집합에서만 참이어야 한다(BFS가 그 집합을 다 돌면 끝난다). 시작 칸은
`passable`과 무관하게 출발점이 되고, 목표 칸은 `passable`이 참이어야 닿을 수 있다(시작 칸이
목표이면 `passable`과 무관하게 거리 0으로 닿는다).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from mas_sandbox.core.models import Direction, Position, yx_key


@dataclass(frozen=True)
class BfsTree:
    """`start`에서 닿을 수 있는 모든 칸의 거리와 부모. `bfs_tree()`가 만든다."""

    start: Position
    distance: Mapping[Position, int]
    parent: Mapping[Position, Position]

    def nearest(self, goals: Collection[Position]) -> Position | None:
        """닿을 수 있는 `goals` 중 `(거리, y, x)`가 가장 작은 칸. 하나도 없으면 `None`."""
        reachable = [g for g in goals if g in self.distance]
        if not reachable:
            return None
        return min(reachable, key=lambda g: (self.distance[g], *yx_key(g)))

    def path_to(self, goal: Position) -> list[Position] | None:
        """`start`부터 `goal`까지의 칸 목록(양 끝 포함). 닿을 수 없으면 `None`."""
        if goal not in self.distance:
            return None
        path = [goal]
        while path[-1] != self.start:
            path.append(self.parent[path[-1]])
        path.reverse()
        return path


def bfs_tree(passable: Callable[[Position], bool], start: Position) -> BfsTree:
    """`start`에서 4방향 BFS를 끝까지 돌린다. 여러 목표를 한 번의 탐색으로 비교할 때 쓴다."""
    distance: dict[Position, int] = {start: 0}
    parent: dict[Position, Position] = {}
    frontier = [start]
    while frontier:
        next_frontier: list[Position] = []
        for cell in frontier:
            for direction in Direction:
                neighbor = cell.moved(direction)
                if neighbor in distance or not passable(neighbor):
                    continue
                distance[neighbor] = distance[cell] + 1
                parent[neighbor] = cell
                next_frontier.append(neighbor)
        frontier = next_frontier
    return BfsTree(start, distance, parent)


def bfs_path(
    passable: Callable[[Position], bool], start: Position, goals: Collection[Position]
) -> list[Position] | None:
    """`start`에서 가장 가까운 목표까지의 최단 경로(양 끝 포함).

    `start`가 목표면 `[start]`, 닿을 수 있는 목표가 없거나 `goals`가 비었으면 `None`.
    """
    tree = bfs_tree(passable, start)
    target = tree.nearest(goals)
    return None if target is None else tree.path_to(target)
