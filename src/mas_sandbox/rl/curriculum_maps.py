"""Disjoint train, promotion and audit maps for the five RL-06 stages."""

import hashlib
from dataclasses import dataclass, replace

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.splits import generate, transform
from mas_sandbox.rl.transfer import TINY, layouts
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.scenarios.maps import distances_from, parse_map_bytes

SEED = 61006
# side length, training count, count for each of promotion and audit
SIZES = ((3, 6, 3), (5, 8, 3), (5, 24, 8), (5, 48, 12), (7, 48, 12))


@dataclass(frozen=True)
class Stage:
    training: tuple[ScenarioConfig, ...]
    gate: tuple[ScenarioConfig, ...]
    audit: tuple[ScenarioConfig, ...]


def canonical(size: int, cells: tuple[int, ...]) -> tuple[int, ...]:
    def key(turn: int, mirror: bool) -> tuple[int, ...]:
        a, b, *walls = (transform(i, turn, mirror, size) for i in cells)
        return (size, a, b, *sorted(walls))

    return min(key(n, m) for n in range(4) for m in (False, True))


def build_maps() -> tuple[Stage, ...]:
    config = load_scenario_config(TINY)
    previous = generate(config)
    used = {canonical(5, e.cells) for e in previous.train + previous.validation + previous.final}
    used.update(canonical(5, (a, b, c)) for _, a, b, c in layouts())
    rng = DeterministicRng(SEED)
    stages = []
    for level, (size, count, hold) in enumerate(SIZES, 1):
        maps: list[ScenarioConfig] = []
        for _ in range(10000):
            if len(maps) == count + 2 * hold:
                break
            start, target, *rest = rng.shuffle(range(size * size))
            if level == 2:
                start = 0
                if target == 0:
                    continue
            walls = rest[: len(maps) % 4] if level >= 4 else []
            key = canonical(size, (start, target, *walls))
            if key in used:
                continue
            cells = ["."] * (size * size)
            cells[start], cells[target] = "1", "E"
            for wall in walls:
                cells[wall] = "#"
            data = "".join(
                "".join(cells[i : i + size]) + "\n" for i in range(0, len(cells), size)
            ).encode()
            parsed = parse_map_bytes(data)
            steps = distances_from(parsed.grid, parsed.start_of(1)).get(parsed.exit_candidates[0])
            if (
                steps is None
                or steps + 1 > config.rules.max_ticks
                or (steps + 1) * config.rules.energy_per_tick > config.rules.initial_energy
            ):
                continue
            used.add(key)
            maps.append(
                replace(config, parsed_map=parsed, map_sha256=hashlib.sha256(data).hexdigest())
            )
        if len(maps) != count + 2 * hold:
            raise ValueError(f"Insufficient unique maps at level {level}")
        stages.append(
            Stage(
                tuple(maps[:count]), tuple(maps[count : count + hold]), tuple(maps[count + hold :])
            )
        )
    return tuple(stages)
