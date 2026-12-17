"""현재 시야만 사용하는 Utility AI.

후보 점수 = value_weight * 가치 - distance_weight * BFS 거리
            - contention_weight * 경쟁자 수.
가치는 LOOT이면 score_loot, SUPPLY이면 회복 가능량 * (1 + 3 * 에너지 부족률),
EXIT이면 (score_extraction + inventory * score_loot) * 귀환 필요도다.
귀환 필요도 = max(에너지 부족률, min(inventory / 3, 1)).
경쟁자는 목표까지 맨해튼 거리가 자신의 BFS 거리 이하인 보이는 Agent다.
가중치 기본값 1, 2, 5는 실험 전에 고정하며 학습이나 경험 기억은 없다.
"""

from collections.abc import Mapping
from typing import Final

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Position, ResourceType, TileType, yx_key
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.base import MetadataValue, PolicyDecision, PolicyNotResetError
from mas_sandbox.policies.greedy import (
    PASSABLE_TILES,
    GreedyPolicy,
    _check_threshold,
    _direction_to,
)
from mas_sandbox.policies.pathfinding import bfs_tree


class UtilityPolicy:
    policy_id: Final = "utility"
    version: Final = "2"

    def __init__(
        self, *, value_weight: int = 1, distance_weight: int = 2, contention_weight: int = 5
    ) -> None:
        self._weights = {
            "value_weight": _check_threshold("value_weight", value_weight),
            "distance_weight": _check_threshold("distance_weight", distance_weight),
            "contention_weight": _check_threshold("contention_weight", contention_weight),
        }
        self._rng: DeterministicRng | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return dict(self._weights)

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._rng = DeterministicRng(seed)

    def decide(self, observation: Observation) -> PolicyDecision:
        if self._rng is None:
            raise PolicyNotResetError("reset()을 먼저 불러야 한다")
        me, rules = observation.self_state, observation.public_rules
        occupied = {a.position for a in observation.visible_agents}
        floor = {
            t.position
            for t in observation.visible_tiles
            if t.tile in PASSABLE_TILES and t.position not in occupied
        }
        tree = bfs_tree(floor.__contains__, me.position)
        shortage = 1 - me.energy / rules.max_energy
        candidates: list[tuple[float, int, int, int, str, Position]] = []

        def add(position: Position, kind: str, value: float) -> None:
            distance = tree.distance.get(position)
            # 이동 후 살아 있어야 한다. 탈출은 무료이고 보급은 소모 전에 회복한다.
            reserve = rules.energy_per_tick if kind == "LOOT" else 1
            if distance is None or distance * rules.energy_per_tick + reserve > me.energy:
                return
            contention = sum(
                abs(a.position.x - position.x) + abs(a.position.y - position.y) <= distance
                for a in observation.visible_agents
            )
            score = (
                self._weights["value_weight"] * value
                - self._weights["distance_weight"] * distance
                - self._weights["contention_weight"] * contention
            )
            candidates.append((-score, distance, *yx_key(position), kind, position))

        for r in observation.visible_resources:
            if r.type is ResourceType.SUPPLY:
                recoverable = min(rules.supply_gain, rules.max_energy - me.energy)
                if recoverable:
                    add(r.position, "SUPPLY", recoverable * (1 + 3 * shortage))
            else:
                add(r.position, "LOOT", rules.score_loot)
        for t in observation.visible_tiles:
            if t.tile is TileType.EXIT:
                urgency = max(shortage, min(me.inventory / 3, 1))
                add(
                    t.position,
                    "EXIT",
                    (rules.score_extraction + me.inventory * rules.score_loot) * urgency,
                )
        if not candidates:
            return GreedyPolicy._wander(observation, self._rng)
        negative_score, distance, _, _, kind, target = min(candidates)
        if target == me.position:
            action = Action.extract() if kind == "EXIT" else Action.collect()
        else:
            path = tree.path_to(target)
            assert path is not None
            action = Action.move(_direction_to(me.position, path[1]))
        return PolicyDecision(
            action,
            f"utility {kind} ({target.x},{target.y}) d={distance} score={-negative_score:.3f}",
        )
