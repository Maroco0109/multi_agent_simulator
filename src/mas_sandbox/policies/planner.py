"""Persistent goals and BFS over observed world memory."""

from collections.abc import Mapping
from typing import ClassVar

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction, Position, ResourceType, TileType
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.base import MetadataValue, PolicyDecision, PolicyNotResetError
from mas_sandbox.policies.greedy import PASSABLE_TILES, GreedyPolicy, _direction_to
from mas_sandbox.policies.memory import WorldMemory
from mas_sandbox.policies.pathfinding import bfs_tree


class PlannerPolicy:
    policy_id: ClassVar[str] = "planner"
    version: ClassVar[str] = "1"

    def __init__(self, *, memory: bool = True) -> None:
        if not isinstance(memory, bool):
            raise TypeError("memory must be bool")
        self._remember = memory
        self.world = WorldMemory()
        self._goal: tuple[str, Position] | None = None
        self._rng: DeterministicRng | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {"memory": self._remember}

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._rng = DeterministicRng(seed)
        self.world = WorldMemory()
        self._goal = None

    def decide(self, observation: Observation) -> PolicyDecision:
        if self._rng is None:
            raise PolicyNotResetError("reset() first")
        if not self._remember:
            self.world = WorldMemory()
            self._goal = None
        self.world.update(observation)
        me = observation.self_state
        occupied = {a.position for a in observation.visible_agents}
        floor = {p for p, tile in self.world.tiles.items() if tile in PASSABLE_TILES} - occupied
        tree = bfs_tree(floor.__contains__, me.position)
        supplies = [p for p, r in self.world.resources.items() if r is ResourceType.SUPPLY]
        loot = [p for p, r in self.world.resources.items() if r is ResourceType.LOOT]
        exits = [p for p, t in self.world.tiles.items() if t is TileType.EXIT]
        frontier = [
            p
            for p in tree.distance
            if p != me.position
            and any(
                observation.in_bounds(q := p.moved(d)) and q not in self.world.tiles
                for d in Direction
            )
        ]
        exit_target = tree.nearest(exits)
        # Include the EXTRACT action in the return energy estimate.
        must_return = (
            exit_target is not None
            and me.energy
            <= (tree.distance[exit_target] + 1) * observation.public_rules.energy_per_tick + 5
        )
        choices = []
        if me.energy <= 30 and me.energy < observation.public_rules.max_energy:
            choices.append(("SUPPLY", supplies))
        if me.inventory >= 3 or me.energy <= 20 or must_return:
            choices.append(("EXIT", exits))
        choices.extend([("LOOT", loot), ("FRONTIER", frontier)])
        for kind, candidates in choices:
            target = tree.nearest(candidates)
            if target is None:
                continue
            if self._goal is not None:
                old_kind, old_target = self._goal
                if old_kind == kind and old_target in candidates and old_target in tree.distance:
                    target = old_target
            self._goal = kind, target
            if target == me.position:
                action = Action.extract() if kind == "EXIT" else Action.collect()
            else:
                path = tree.path_to(target)
                assert path is not None
                action = Action.move(_direction_to(me.position, path[1]))
            return PolicyDecision(
                action,
                f"planner {kind} ({target.x},{target.y})",
                {"goal_kind": kind, "goal_x": target.x, "goal_y": target.y},
            )
        self._goal = None
        return GreedyPolicy._wander(observation, self._rng)


class StatelessPlanner(PlannerPolicy):
    policy_id = "planner_off"

    def __init__(self) -> None:
        super().__init__(memory=False)

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {}
