"""Deterministic cooperation layouts and geometric transport feasibility."""

from collections import deque

from mas_sandbox.core.models import Direction, GridMap, Position, Rules, TileType
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.core.transport import Carrier, TransportSpec, TransportState
from mas_sandbox.scenarios.cooperation import CooperationConfig


def _walkable(grid: GridMap, p: Position) -> bool:
    return grid.in_bounds(p) and grid.tile_at(p) != TileType.WALL


def _reachable(
    grid: GridMap,
    start: Position,
    blocked: Position | None = None,
    targets: set[Position] | None = None,
) -> set[Position]:
    seen = {start}
    queue = deque([start])
    while queue and (targets is None or not targets <= seen):
        current = queue.popleft()
        for direction in Direction:
            p = current.moved(direction)
            if p != blocked and _walkable(grid, p) and p not in seen:
                seen.add(p)
                queue.append(p)
    return seen


def formation_reachable(grid: GridMap, cargo: Position, exit_pos: Position) -> bool:
    """Search lead/support pairs; rejoining requires a walk around the stationary lead."""
    initial = [(cargo, cargo.moved(d)) for d in Direction if _walkable(grid, cargo.moved(d))]
    seen = set(initial)
    regions: dict[tuple[Position, Position], set[Position]] = {}
    queue = deque(initial)
    while queue:
        lead, support = queue.popleft()
        if lead == exit_pos:
            return True
        candidates = [(lead.moved(d), support.moved(d)) for d in Direction]
        if (lead, support) not in regions:
            adjacent = {lead.moved(d) for d in Direction if _walkable(grid, lead.moved(d))}
            # Stop as soon as every possible support square has been reached.
            region = adjacent & _reachable(grid, support, blocked=lead, targets=adjacent)
            for neighbor in region:
                regions[lead, neighbor] = region
        candidates.extend((lead, p) for p in regions[lead, support])
        for pair in candidates:
            if pair not in seen and all(_walkable(grid, p) for p in pair):
                seen.add(pair)
                queue.append(pair)
    return False


def validate_world(spec: TransportSpec, state: TransportState) -> None:
    exits = [
        Position(x, y)
        for y, row in enumerate(spec.grid.tiles)
        for x, tile in enumerate(row)
        if tile == TileType.EXIT
    ]
    if len(exits) != 1:
        raise ValueError("EXIT_COUNT")
    reachable = _reachable(spec.grid, state.cargo)
    if any(agent.position not in reachable for agent in state.agents):
        raise ValueError("START_UNREACHABLE")
    if not formation_reachable(spec.grid, state.cargo, exits[0]):
        raise ValueError("FORMATION_UNREACHABLE")


def parse_world(text: str, seed: int = 42) -> tuple[TransportSpec, TransportState]:
    rows = text.strip("\r\n").splitlines()
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("MAP_SHAPE")
    markers: dict[str, list[Position]] = {}
    for y, row in enumerate(rows):
        for x, char in enumerate(row):
            if char not in "#.ABC$ES":
                raise ValueError("MAP_SYMBOL")
            markers.setdefault(char, []).append(Position(x, y))
    if any(len(markers.get(key, [])) != 1 for key in "ABC$E"):
        raise ValueError("MAP_MARKERS")
    grid = GridMap(
        len(rows[0]),
        len(rows),
        tuple(
            tuple(
                TileType.WALL if c == "#" else TileType.EXIT if c == "E" else TileType.EMPTY
                for c in row
            )
            for row in rows
        ),
    )
    spec = TransportSpec(grid, Rules(200, 100, 100, 1, 20, 3), seed)
    state = TransportState(
        0,
        tuple(Carrier(key, markers[key][0], 100) for key in "ABC"),
        markers["$"][0],
        tuple(markers.get("S", [])),
    )
    validate_world(spec, state)
    return spec, state


def generate_world(
    config: CooperationConfig,
    seed: int,
    terrain: str = "default",
    *,
    rejected_reasons: list[str] | None = None,
) -> tuple[TransportSpec, TransportState]:
    if terrain not in ("default", "open", "bottleneck", "rooms"):
        raise ValueError("UNKNOWN_TERRAIN")
    if min(config.width, config.height) < 6:
        raise ValueError("MAP_TOO_SMALL")
    rng = DeterministicRng(derive_seed(seed, "cooperation", terrain))
    # Bounded retries keep rejected layouts out of the evaluation population.
    rejected: dict[str, int] = {}
    for _ in range(100):
        w, h = config.width, config.height
        tiles = [
            [
                TileType.WALL if x in (0, w - 1) or y in (0, h - 1) else TileType.EMPTY
                for x in range(w)
            ]
            for y in range(h)
        ]
        if terrain == "bottleneck":
            for y in range(1, h - 1):
                if y not in (h // 2, h // 2 + 1):
                    tiles[y][w // 2] = TileType.WALL
        if terrain == "rooms":
            # Each quadrant has two doorways. Keep the central pillar closed.
            for y in range(1, h - 1):
                if y not in (h // 4, h // 4 + 1, 3 * h // 4 - 1, 3 * h // 4) or y == h // 2:
                    tiles[y][w // 2] = TileType.WALL
            for x in range(1, w - 1):
                if x not in (w // 4, w // 4 + 1, 3 * w // 4 - 1, 3 * w // 4) or x == w // 2:
                    tiles[h // 2][x] = TileType.WALL
        if terrain == "default":
            for y in range(1, h - 1):
                for x in range(1, w - 1):
                    if rng.randbelow(10) == 0:
                        tiles[y][x] = TileType.WALL
        cells = rng.shuffle(
            [Position(x, y) for y in range(h) for x in range(w) if tiles[y][x] == TileType.EMPTY]
        )
        if len(cells) < 5 + config.supply_cells:
            raise ValueError("INSUFFICIENT_CELLS")
        cargo, exit_pos, *rest = cells
        tiles[exit_pos.y][exit_pos.x] = TileType.EXIT
        spec = TransportSpec(
            GridMap(w, h, tuple(tuple(row) for row in tiles)),
            Rules(
                config.max_ticks,
                config.initial_energy,
                config.max_energy,
                config.energy_per_tick,
                config.supply_gain,
                config.vision_radius,
            ),
            seed,
        )
        state = TransportState(
            0,
            tuple(
                Carrier(key, p, config.initial_energy)
                for key, p in zip("ABC", rest[:3], strict=True)
            ),
            cargo,
            tuple(rest[3 : 3 + config.supply_cells]),
        )
        try:
            validate_world(spec, state)
        except ValueError as exc:
            reason = str(exc)
            if rejected_reasons is not None:
                rejected_reasons.append(reason)
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        return spec, state
    raise ValueError(f"NO_VALID_LAYOUT: {rejected}")
