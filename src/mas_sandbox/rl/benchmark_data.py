"""Shared evaluation cases, score validation and offline playback."""

import math
import warnings
from collections.abc import Iterator
from pathlib import Path

from mas_sandbox import __version__
from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.observation import Observation
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

CASES = tuple(("loop" if seed < 9015 else "fork", seed) for seed in range(9000, 9030))
TRAINED = {"ppo", "evolution", "revision", "failure", "search"}
METHODS = TRAINED | {"planner", "greedy", "utility", "fm", "goal"}
STEP_LIMIT = 100
TIME_LIMIT = 0.1


def validate_race_row(row: dict[str, str], *, final: bool) -> None:
    """Check the three-agent, 12-loot RL-10/11 evaluation contract before aggregation."""
    escaped, exhausted, timeout = int(row["escaped"]), int(row["exhausted"]), int(row["timeout"])
    loot, seen, arrived = int(row["secured"]), int(row["seen"]), int(row["arrived"])
    ticks, decisions = int(row["ticks"]), int(row["decisions"])
    overrides, triggered = int(row["overrides"]), int(row["triggered"])
    if not (
        0 <= escaped <= arrived <= seen <= 3
        and min(exhausted, timeout) >= 0
        and escaped + exhausted + timeout == 3
        and 0 <= loot <= 12
        and (escaped or not loot)
        and int(row["score"]) == 20 * escaped + 10 * loot
        and 1 <= ticks <= 200
        and ticks + 2 <= decisions <= ticks * 3
        and 0 <= overrides <= triggered <= decisions
    ):
        raise ValueError(f"Impossible race result: {row}")
    if final:
        seconds = float(row["seconds"])
        if not (
            math.isfinite(seconds)
            and seconds >= 0
            and 0 <= int(row["collisions"]) <= decisions
            and 0 <= int(row["errors"]) <= int(row["calls"])
        ):
            raise ValueError(f"Invalid race telemetry: {row}")


def training_seeds(method: str) -> tuple[int, ...]:
    return (11, 22, 33) if method in TRAINED else (0,)


def scenario_config(name: str) -> ScenarioConfig:
    if name not in ("loop", "fork"):
        raise ValueError("unknown benchmark map")
    return load_scenario_config(Path(f"configs/resource_race_{name}.toml"))


def playback(
    env: RaceEnv, seed: int, steps: object
) -> Iterator[tuple[dict[str, Observation], int]]:
    """Yield initial and post-step views and cumulative score as env advances."""
    if not isinstance(steps, list):
        raise ValueError("Expected step list")
    views = env.reset(seed)
    score = 0
    previous = 0.0
    yield views, score
    for step in steps:
        if not isinstance(step, (tuple, list)) or len(step) != 3:
            raise ValueError("Malformed step")
        moves, points, elapsed = step
        if (
            type(elapsed) not in (int, float)
            or not math.isfinite(elapsed)
            or elapsed < previous
            or type(points) is not int
            or points < 0
        ):
            raise ValueError("Invalid score or time")
        previous = elapsed
        if not views or not isinstance(moves, dict) or set(moves) != set(views):
            raise ValueError("Unexpected active agents")
        if any(
            type(i) is not int
            or not 0 <= i < len(ACTIONS)
            or ACTIONS[i] not in views[k].legal_actions
            for k, i in moves.items()
        ):
            raise ValueError("invalid replay action")
        views, _, _, _, scores = env.step({k: ACTIONS[i] for k, i in moves.items()})
        if sum(scores.values()) != points:
            raise ValueError("Step score mismatch")
        score += points
        yield views, score
    if views:
        raise ValueError("incomplete episode")


def world_manifest() -> dict[str, object]:
    configs = {name: scenario_config(name) for name in ("loop", "fork")}
    initial = {}
    for name, seed in CASES:
        spec, state = generate_world(configs[name], seed)
        initial[str(seed)] = state_checksum(static_hash(spec), state)
    return dict(
        maps={k: v.map_sha256 for k, v in configs.items()},
        scenarios={k: v.to_dict() for k, v in configs.items()},
        initial=initial,
        version=2,
        engine=__version__,
        actions=[a.to_dict() for a in ACTIONS],
    )


def check_worlds(manifest: dict[str, object]) -> None:
    current = world_manifest()
    if manifest.get("maps") != current["maps"]:
        raise ValueError("changed map")
    if not {"version", "scenarios", "initial"}.intersection(manifest):
        warnings.warn("legacy manifest: scenario settings unavailable", stacklevel=2)
    elif manifest.get("version") != 2 or manifest.get("scenarios") != current["scenarios"]:
        raise ValueError("changed scenario or unsupported manifest")
    elif any(manifest.get(k) != current[k] for k in ("engine", "actions")):
        raise ValueError("changed engine or action encoding")
    elif manifest.get("initial") != current["initial"]:
        raise ValueError("changed initial world")
