"""Observation-only return rules layered over legal proposals from a frozen policy."""

from dataclasses import dataclass, field
from enum import StrEnum

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import TileType
from mas_sandbox.core.observation import Observation
from mas_sandbox.policies.greedy import PASSABLE_TILES, _direction_to
from mas_sandbox.policies.memory import WorldMemory
from mas_sandbox.policies.pathfinding import bfs_tree


class Mode(StrEnum):
    PURE = "pure"
    EXTRACT = "extract"
    RUSH = "rush"
    CONDITIONAL = "conditional"


@dataclass
class ReturnRule:
    """Create one per agent per episode. A triggered return persists through detours."""

    mode: Mode
    world: WorldMemory = field(default_factory=WorldMemory)
    reason: str | None = None

    def decide(self, obs: Observation, proposal: Action) -> tuple[Action, str | None]:
        if proposal not in obs.legal_actions:
            raise ValueError("Illegal policy proposal")
        if self.mode == Mode.PURE:
            return proposal, None
        if self.mode == Mode.EXTRACT:
            if Action.extract() in obs.legal_actions:
                return Action.extract(), "on_exit"
            return proposal, None

        self.world.update(obs)
        exits = [p for p, tile in self.world.tiles.items() if tile is TileType.EXIT]
        if not exits:
            return proposal, None
        occupied = {agent.position for agent in obs.visible_agents}
        here = obs.self_position()
        tree = bfs_tree(
            lambda p: p not in occupied and self.world.tiles.get(p) in PASSABLE_TILES, here
        )
        target = tree.nearest(exits)
        if target is None:
            return proposal, None
        if self.reason is None:
            needed = tree.distance[target] + 1
            if self.mode == Mode.RUSH:
                self.reason = "known_exit"
            elif obs.self_state.inventory >= 3:
                self.reason = "loot"
            elif obs.self_energy() <= needed * obs.public_rules.energy_per_tick + 5:
                self.reason = "energy"
            elif obs.public_rules.max_ticks - obs.tick + 1 <= needed + 5:
                self.reason = "deadline"
        if self.reason is None:
            return proposal, None
        if target == here:
            action = Action.extract()
        else:
            path = tree.path_to(target)
            assert path is not None
            action = Action.move(_direction_to(here, path[1]))
        if action not in obs.legal_actions:
            return proposal, None
        return action, self.reason
