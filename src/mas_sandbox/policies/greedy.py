"""GreedyPolicy: 현재 관측으로 SUPPLY·EXIT·LOOT 중 목표를 골라 BFS로 다가간다(F06, PLAN §7.3).

규칙과 동점 처리는 DD-25를 따른다.

"알려진 통과 가능 칸"은 보이는 칸 중 EMPTY·EXIT이면서 다른 Agent가 서 있지 않은 칸이다. 자기
위치에서 BFS를 한 번 돌려 닿을 수 있는 목표만 후보로 두고, 같은 거리면 `(y, x)`가 작은 목표를
고른다. 판단 순서:

1. `energy <= low_energy`이고 닿을 수 있는 SUPPLY가 있으면 가장 가까운 SUPPLY.
2. 1이 아니고 (`inventory >= return_loot` 또는 `energy <= critical_energy`)이며 닿을 수 있는
   EXIT가 있으면 가장 가까운 EXIT.
3. 그 외 닿을 수 있는 LOOT가 있으면 가장 가까운 LOOT.
4. 목표가 현재 칸이면 SUPPLY·LOOT는 COLLECT, EXIT는 EXTRACT. 아니면 BFS 경로 첫 칸 방향으로 MOVE.
5. 목표가 없으면 legal MOVE 중 하나를 난수로, MOVE가 없으면 WAIT.

다른 Agent의 칸을 통과 불가로 보므로 막힌 길로 같은 실패 이동을 반복하지 않는다. 기억이 없어서
시야 밖 목표는 모른다(지속 기억은 F13 Planner).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from mas_sandbox.core.actions import Action, ActionType
from mas_sandbox.core.models import Direction, Position, ResourceType, TileType
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.base import MetadataValue, PolicyDecision, PolicyNotResetError
from mas_sandbox.policies.pathfinding import bfs_tree

PASSABLE_TILES: Final = frozenset({TileType.EMPTY, TileType.EXIT})


def _check_threshold(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name}는 int여야 한다: {value!r}")
    if value < 0:
        raise ValueError(f"{name}는 0 이상이어야 한다: {value}")
    return value


def _direction_to(here: Position, step: Position) -> Direction:
    for direction in Direction:
        if here.moved(direction) == step:
            return direction
    raise ValueError(f"{step}는 {here}의 인접 칸이 아니다")


class GreedyPolicy:
    """설명 가능한 기준선. 임계값 세 개가 파라미터이고 manifest에 기록된다(DD-25)."""

    policy_id: Final = "greedy"
    version: Final = "1"

    def __init__(
        self, *, low_energy: int = 30, return_loot: int = 3, critical_energy: int = 20
    ) -> None:
        self._low_energy = _check_threshold("low_energy", low_energy)
        self._return_loot = _check_threshold("return_loot", return_loot)
        self._critical_energy = _check_threshold("critical_energy", critical_energy)
        self._rng: DeterministicRng | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {
            "low_energy": self._low_energy,
            "return_loot": self._return_loot,
            "critical_energy": self._critical_energy,
        }

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._rng = DeterministicRng(seed)

    def decide(self, observation: Observation) -> PolicyDecision:
        if self._rng is None:
            raise PolicyNotResetError("reset()을 먼저 불러야 한다")
        me = observation.self_state
        here = me.position

        occupied = {a.position for a in observation.visible_agents}
        known = frozenset(
            t.position
            for t in observation.visible_tiles
            if t.tile in PASSABLE_TILES and t.position not in occupied
        )
        tree = bfs_tree(known.__contains__, here)

        supplies = [
            r.position for r in observation.visible_resources if r.type is ResourceType.SUPPLY
        ]
        loots = [r.position for r in observation.visible_resources if r.type is ResourceType.LOOT]
        exits = [t.position for t in observation.visible_tiles if t.tile is TileType.EXIT]

        target: Position | None = None
        rule, kind = 0, ""
        # 에너지가 가득이면 SUPPLY 수집은 SUPPLY_FULL이다(DD-05). low_energy를 max_energy 이상으로
        # 준 설정에서 rule 1이 그 칸에서 실패를 반복하지 않게 막는다.
        if me.energy <= self._low_energy and me.energy < observation.public_rules.max_energy:
            target, rule, kind = tree.nearest(supplies), 1, "SUPPLY"
        if target is None and (
            me.inventory >= self._return_loot or me.energy <= self._critical_energy
        ):
            target, rule, kind = tree.nearest(exits), 2, "EXIT"
        if target is None:
            target, rule, kind = tree.nearest(loots), 3, "LOOT"

        if target is None:
            return self._wander(observation, self._rng)

        reason = f"rule{rule} {kind} ({target.x},{target.y}) d={tree.distance[target]}"
        if target == here:
            action = Action.extract() if kind == "EXIT" else Action.collect()
            return PolicyDecision(action, reason)
        path = tree.path_to(target)
        assert path is not None  # nearest()가 닿을 수 있는 목표만 돌려준다.
        return PolicyDecision(Action.move(_direction_to(here, path[1])), reason)

    @staticmethod
    def _wander(observation: Observation, rng: DeterministicRng) -> PolicyDecision:
        moves = [a for a in observation.legal_actions if a.type is ActionType.MOVE]
        if not moves:
            return PolicyDecision(Action.wait(), "rule5 WAIT (no legal move)")
        action = rng.choice(moves)
        assert action.direction is not None
        return PolicyDecision(action, f"rule5 MOVE {action.direction.name} (no target)")
