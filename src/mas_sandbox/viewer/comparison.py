"""Verified offline frames from the ADV-08 action archive."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from mas_sandbox.core.models import AgentStatus, Position, WorldSpec, WorldState
from mas_sandbox.rl.benchmark_report import CASES, METHODS, TRAINED
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.evolution import config
from mas_sandbox.viewer.controller import vision_from_observation


@dataclass(frozen=True)
class Frame:
    state: WorldState
    spec: WorldSpec
    score: int
    vision: dict[str, frozenset[Position]]
    failures: tuple[str, ...]


@dataclass(frozen=True)
class Replay:
    label: str
    scenario: str
    seed: int
    frames: tuple[Frame, ...]


def _key(label: str) -> tuple[str, int]:
    parts = label.split(":")
    method = parts[0]
    if method not in METHODS or len(parts) > 2:
        raise ValueError("Unknown benchmark label")
    train = int(parts[1]) if len(parts) == 2 else 0
    if train not in ((11, 22, 33) if method in TRAINED else (0,)):
        raise ValueError("Invalid training seed")
    return method, train


def _replay(label: str, scenario: str, seed: int, steps: object) -> Replay:
    if not isinstance(steps, list):
        raise ValueError("Expected step list")
    env = RaceEnv(config("_" + scenario))
    views = env.reset(seed)
    score = 0
    frames = [
        Frame(
            env.state,
            env.spec,
            0,
            {k: vision_from_observation(v).cells for k, v in views.items()},
            (),
        )
    ]
    previous = 0.0
    for step in steps:
        if not isinstance(step, list) or len(step) != 3:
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
            raise ValueError("Illegal replay action")
        active = set(views)
        views, _, _, _, scores = env.step({k: ACTIONS[i] for k, i in moves.items()})
        if sum(scores.values()) != points:
            raise ValueError("Step score mismatch")
        score += points
        failures = tuple(
            a.agent_id
            for a in env.state.agents
            if a.agent_id in active and a.status in (AgentStatus.EXHAUSTED, AgentStatus.TIMED_OUT)
        )
        frames.append(
            Frame(
                env.state,
                env.spec,
                score,
                {k: vision_from_observation(v).cells for k, v in views.items()},
                failures,
            )
        )
    if views:
        raise ValueError("Incomplete episode")
    return Replay(label, scenario, seed, tuple(frames))


def load_pair(path: Path, seed: int, left: str, right: str) -> tuple[Replay, Replay]:
    """Rebuild two complete episodes without policy or model calls."""
    if type(seed) is not int or seed not in {n for _, n in CASES}:
        raise ValueError("Unknown benchmark seed")
    scenario = next(s for s, n in CASES if n == seed)
    keys = {_key(left), _key(right)}
    selected: dict[tuple[str, int], object] = {}
    with path.open() as file:
        for line in file:
            row = json.loads(line)
            if not isinstance(row, list) or len(row) != 5:
                raise ValueError("Malformed trace")
            method, train, recorded_scenario, recorded_seed, steps = row
            if type(recorded_seed) is not int or type(train) is not int:
                raise ValueError("Invalid trace seed")
            if recorded_seed != seed or (method, train) not in keys:
                continue
            key = method, train
            if recorded_scenario != scenario or key in selected:
                raise ValueError("Map mismatch or duplicate episode")
            selected[key] = steps
    if set(selected) != keys:
        raise ValueError("Missing selected episode")
    pair = tuple(_replay(label, scenario, seed, selected[_key(label)]) for label in (left, right))
    a, b = pair
    if a.frames[0] != b.frames[0]:
        raise ValueError("Different initial worlds")
    return a, b
