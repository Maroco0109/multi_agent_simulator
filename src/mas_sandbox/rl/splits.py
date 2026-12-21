"""RL-05: disjoint 5x5 map families, stratified by shortest path length."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from itertools import permutations

from mas_sandbox.core.models import Position
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.pathfinding import bfs_tree
from mas_sandbox.rl.transfer import layout, layouts
from mas_sandbox.scenarios.config import ScenarioConfig

type Cells = tuple[int, int, int]
SEED = 20261221
# Number per ten maps at each distance, shared across splits.
QUOTA = {1: 1, 2: 2, 3: 2, 4: 2, 5: 1, 6: 1, 7: 1}


def transform(cell: int, turns: int, mirror: bool, size: int = 5) -> int:
    x, y = cell % size, cell // size
    if mirror:
        x = size - 1 - x
    for _ in range(turns):
        x, y = size - 1 - y, x
    return y * size + x


def family(cells: Cells) -> Cells:
    start, exit_cell, wall = cells
    return min(
        (transform(start, n, m), transform(exit_cell, n, m), transform(wall, n, m))
        for n in range(4)
        for m in (False, True)
    )


def distance(cells: Cells) -> int:
    start, target, wall = (Position(i % 5, i // 5) for i in cells)
    tree = bfs_tree(lambda p: 0 <= p.x < 5 and 0 <= p.y < 5 and p != wall, start)
    return tree.distance[target]


@dataclass(frozen=True)
class Entry:
    cells: Cells
    moves: int
    digest: str


@dataclass(frozen=True)
class Split:
    train: tuple[Entry, ...]
    validation: tuple[Entry, ...]
    final: tuple[Entry, ...]
    seed: int

    def digest(self) -> str:
        payload = [
            self.seed,
            [[e.digest for e in group] for group in (self.train, self.validation, self.final)],
        ]
        return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def generate(config: ScenarioConfig, seed: int = SEED) -> Split:
    rng = DeterministicRng(seed)
    excluded = {family((s, e, w)) for _, s, e, w in layouts()}
    buckets: dict[int, list[Cells]] = defaultdict(list)
    for cells in rng.shuffle(list(permutations(range(25), 3))):
        group = family(cells)
        if group in excluded:
            continue
        excluded.add(group)
        moves = distance(cells)
        if (
            moves + 1 <= config.rules.max_ticks
            and (moves + 1) * config.rules.energy_per_tick <= config.rules.initial_energy
        ):
            buckets[moves].append(cells)

    def take(size: int) -> tuple[Entry, ...]:
        result = []
        for moves, count in QUOTA.items():
            for _ in range(size // 10 * count):
                if not buckets[moves]:
                    raise ValueError(f"Not enough solvable maps at distance {moves}")
                cells = buckets[moves].pop()
                result.append(Entry(cells, moves, layout(config, *cells).map_sha256))
        return tuple(rng.shuffle(result))

    return Split(take(100), take(30), take(100), seed)
