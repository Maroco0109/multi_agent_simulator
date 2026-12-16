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

from collections import deque
from collections.abc import Mapping
from typing import ClassVar, Final

from mas_sandbox.core.actions import Action, ActionType
from mas_sandbox.core.models import Direction, Position, ResourceType, TileType, yx_key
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

    policy_id: ClassVar[str] = "greedy"
    remember_exits: ClassVar[bool] = False
    explore: ClassVar[bool] = False
    version: Final = "1"

    def __init__(
        self, *, low_energy: int = 30, return_loot: int = 3, critical_energy: int = 20
    ) -> None:
        self._low_energy = _check_threshold("low_energy", low_energy)
        self._return_loot = _check_threshold("return_loot", return_loot)
        self._critical_energy = _check_threshold("critical_energy", critical_energy)
        self._rng: DeterministicRng | None = None
        self._exits: set[Position] = set()
        self._seen: set[Position] = set()
        self._floor: set[Position] = set()

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {
            "low_energy": self._low_energy,
            "return_loot": self._return_loot,
            "critical_energy": self._critical_energy,
        }

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._rng = DeterministicRng(seed)
        self._exits.clear()
        self._seen.clear()
        self._floor.clear()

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

        if self.remember_exits:
            self._exits.update(exits)
        if self.explore:
            # 과거 지도에는 출구와 일반 바닥을 구분하지 않는다.
            for tile in observation.visible_tiles:
                self._seen.add(tile.position)
                if tile.tile in PASSABLE_TILES:
                    self._floor.add(tile.position)
                else:
                    self._floor.discard(tile.position)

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
            if not exits and self._exits:
                # 현재 관측 안의 경로만 사용한다. 가까워질 수 없으면 기존 규칙으로 복귀.
                def distance(p: Position) -> int:
                    return min(abs(p.x - q.x) + abs(p.y - q.y) for q in self._exits)

                waypoint = min(
                    tree.distance, key=lambda p: (distance(p), tree.distance[p], yx_key(p))
                )
                if distance(waypoint) < distance(here):
                    target, kind = waypoint, "REMEMBERED_EXIT"
        if target is None:
            target, rule, kind = tree.nearest(loots), 3, "LOOT"

        if target is None:
            if self.explore:
                return self._frontier(observation, occupied, self._rng)
            return self._wander(observation, self._rng)

        reason = f"rule{rule} {kind} ({target.x},{target.y}) d={tree.distance[target]}"
        if target == here:
            action = Action.extract() if kind == "EXIT" else Action.collect()
            return PolicyDecision(action, reason)
        path = tree.path_to(target)
        assert path is not None
        return PolicyDecision(Action.move(_direction_to(here, path[1])), reason)

    def _frontier(
        self, obs: Observation, occupied: set[Position], rng: DeterministicRng
    ) -> PolicyDecision:
        here = obs.self_position()
        tree = bfs_tree((self._floor - occupied).__contains__, here)
        frontier = [
            p
            for p in tree.distance
            if p != here
            and any(obs.in_bounds(q := p.moved(d)) and q not in self._seen for d in Direction)
        ]
        target = tree.nearest(frontier)
        if target is None:
            return self._wander(obs, rng)
        path = tree.path_to(target)
        assert path is not None
        reason = f"rule5 FRONTIER ({target.x},{target.y}) d={tree.distance[target]}"
        return PolicyDecision(Action.move(_direction_to(here, path[1])), reason)

    @staticmethod
    def _wander(observation: Observation, rng: DeterministicRng) -> PolicyDecision:
        moves = [a for a in observation.legal_actions if a.type is ActionType.MOVE]
        if not moves:
            return PolicyDecision(Action.wait(), "rule5 WAIT (no legal move)")
        action = rng.choice(moves)
        assert action.direction is not None
        return PolicyDecision(action, f"rule5 MOVE {action.direction.name} (no target)")


class MemoryGreedy(GreedyPolicy):
    policy_id = "memory_greedy"
    remember_exits = True


class FrontierGreedy(GreedyPolicy):
    policy_id = "frontier_greedy"
    explore = True


class FrontierMemoryGreedy(FrontierGreedy):
    policy_id = "frontier_memory_greedy"
    remember_exits = True


class AdaptiveFM(FrontierMemoryGreedy):
    """Choose a frontier by path length, new neighbors and visible competitors."""

    policy_id = "adaptive_fm"

    def __init__(
        self,
        *,
        low_energy: int = 30,
        return_loot: int = 3,
        critical_energy: int = 20,
        exploration_weight: int = 0,
        contention_weight: int = 0,
    ) -> None:
        super().__init__(
            low_energy=low_energy, return_loot=return_loot, critical_energy=critical_energy
        )
        self.gain = _check_threshold("exploration_weight", exploration_weight)
        self.cost = _check_threshold("contention_weight", contention_weight)
        if max(self.gain, self.cost) > 4:
            raise ValueError("frontier weights must be between 0 and 4")

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {**super().params, "exploration_weight": self.gain, "contention_weight": self.cost}

    def _frontier(
        self, obs: Observation, occupied: set[Position], rng: DeterministicRng
    ) -> PolicyDecision:
        here = obs.self_position()
        visited = occupied | {here}
        queue = deque([(here, 0, here)])
        best: tuple[int, int, int, int, Position] | None = None
        while queue:
            p, distance, first = queue.popleft()
            # Every reachable frontier has at least one known predecessor.
            if best is not None and distance - 3 * self.gain > best[0]:
                break
            unknown = 0
            for direction in Direction:
                q = p.moved(direction)
                if q in visited:
                    continue
                if q in self._floor:
                    visited.add(q)
                    queue.append((q, distance + 1, q if p == here else first))
                elif q not in self._seen and obs.in_bounds(q):
                    unknown += 1
            if unknown and distance:
                rivals = sum(abs(a.x - p.x) + abs(a.y - p.y) <= distance for a in occupied)
                cost = distance - self.gain * unknown + self.cost * rivals
                key = (cost, distance, p.y, p.x, first)
                if best is None or key < best:
                    best = key
        if best is None:
            return self._wander(obs, rng)
        _, distance, y, x, first = best
        return PolicyDecision(
            Action.move(_direction_to(here, first)), f"rule5 FRONTIER ({x},{y}) d={distance}"
        )
