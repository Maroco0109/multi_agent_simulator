"""CO-04 목표를 국소 관측 기반 이동으로 변환한다."""

from collections.abc import Mapping

from mas_sandbox.core.cooperation import Command, PolicyInput
from mas_sandbox.core.models import Direction, Position, TileType, yx_key
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies.pathfinding import bfs_tree


def _direction(start: Position, end: Position) -> Direction:
    return next(d for d in Direction if start.moved(d) == end)


def _carry(view: PolicyInput, target: Position | None) -> Command:
    other = next((p.position for p in view.peers if p.agent_id == view.partner), None)
    if other is None or view.cargo is None:
        return "RELEASE"
    # Both carriers see this exact intersection. Private maps and visits cannot affect it.
    common = {
        t.position: t.tile
        for t in view.tiles
        if abs(t.position.x - other.x) + abs(t.position.y - other.y) <= view.vision_radius
    }
    lead = view.cargo
    support = other if view.position == lead else view.position
    offset = Position(support.x - lead.x, support.y - lead.y)

    def passable(p: Position) -> bool:
        q = Position(p.x + offset.x, p.y + offset.y)
        return common.get(p) in (TileType.EMPTY, TileType.EXIT) and common.get(q) in (
            TileType.EMPTY,
            TileType.EXIT,
        )

    tree = bfs_tree(passable, lead)
    exits = [p for p, t in common.items() if t == TileType.EXIT]
    goal = tree.nearest(exits)
    if goal is None:
        options = [p for p in tree.distance if p != lead]
        if not options:
            return "RELEASE"
        # Farthest shared frontier avoids waiting for information the pair cannot see.
        goal = min(
            options,
            key=lambda p: (
                abs(p.x - target.x) + abs(p.y - target.y) if target is not None else 0,
                -tree.distance[p],
                abs(p.y - lead.y),
                -p.x,
                *yx_key(p),
            ),
        )
    path = tree.path_to(goal)
    return _direction(lead, path[1]) if path and len(path) > 1 else "WAIT"


def move(
    view: PolicyInput,
    goal: str,
    target: Position | None,
    visits: Mapping[Position, int],
    seed: int,
) -> Command:
    if view.partner:
        return _carry(view, target if goal == "CARRY" else None)
    if goal == "WAIT":
        return "WAIT"
    tiles = {t.position: t.tile for t in (*view.memory, *view.tiles)}
    occupied = {p.position for p in view.peers}
    allowed = {p for p, t in tiles.items() if t != TileType.WALL} - occupied
    tree = bfs_tree(allowed.__contains__, view.position)
    if goal == "SUPPLY" and view.position in view.supplies:
        return "COLLECT"
    if target is not None and goal in ("GATHER", "SUPPORT"):
        if view.position == target:
            if any(abs(p.x - target.x) + abs(p.y - target.y) == 1 for p in occupied):
                return "LINK"
            return "WAIT"
        if abs(view.position.x - target.x) + abs(view.position.y - target.y) == 1:
            if target in occupied:
                return "LINK"
            if goal == "SUPPORT":
                return "WAIT"
    if goal == "SUPPORT" and target is not None:
        destination = tree.nearest([target.moved(d) for d in Direction])
    elif target is not None and goal in ("GATHER", "SUPPLY"):
        destination = tree.nearest([target])
    else:
        destination = None
    if destination is None:
        frontier = [
            p
            for p in tree.distance
            if p != view.position and any(p.moved(d) not in tiles for d in Direction)
        ]
        candidates = frontier or [p for p in tree.distance if p != view.position]
        destination = min(
            candidates,
            key=lambda p: (
                visits.get(p, 0),
                tree.distance[p],
                derive_seed(seed, "explore", p.x, p.y),
                *yx_key(p),
            ),
            default=None,
        )
    path = tree.path_to(destination) if destination is not None else None
    return _direction(view.position, path[1]) if path and len(path) > 1 else "WAIT"
