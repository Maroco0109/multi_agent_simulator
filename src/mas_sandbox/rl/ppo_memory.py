"""Cumulative, observation-only PPO features. One instance per agent per episode."""

from dataclasses import dataclass, field

from mas_sandbox.core.models import Position, TileType
from mas_sandbox.core.observation import Observation

WIDTH = {"none": 0, "seen": 1, "offset": 3, "visits": 52}


@dataclass
class Memory:
    mode: str
    exit_position: Position | None = None
    visited: set[Position] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.mode not in WIDTH:
            raise ValueError(f"Unknown PPO memory mode: {self.mode}")

    def features(self, obs: Observation) -> list[float]:
        if self.mode == "none":
            return []
        pos = obs.self_position()
        for tile in obs.visible_tiles:
            if tile.tile is TileType.EXIT:
                self.exit_position = tile.position
                break
        result = [float(self.exit_position is not None)]
        if self.mode == "seen":
            return result
        goal = self.exit_position or pos
        rules = obs.public_rules
        result.extend(
            (
                (goal.x - pos.x) / max(1, rules.width - 1),
                (goal.y - pos.y) / max(1, rules.height - 1),
            )
        )
        if self.mode == "visits":
            # Read before writing so the centre bit distinguishes a first visit.
            result.extend(
                float((x, y) in self.visited)
                for y in range(pos.y - 3, pos.y + 4)
                for x in range(pos.x - 3, pos.x + 4)
            )
            self.visited.add(pos)
        return result
