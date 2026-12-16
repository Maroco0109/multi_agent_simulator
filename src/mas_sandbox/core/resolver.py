"""행동 검증과 충돌 해소(F03, PLAN §5.6, DD-04·06·07).

모든 판정은 Tick 시작 상태 하나를 기준으로 한다. Tick 시작 시 다른 ACTIVE Agent가 있는
칸으로의 이동은 전제조건 단계에서 `BLOCKED_OCCUPIED`로 실패하므로, 위치 교환과 연쇄 이동은
별도 코드 없이 불허된다. 그래서 충돌 단계에 남는 경쟁은 "같은 빈 칸"뿐이다.

우선순위 계산(DD-07)과 상태 반영(DD-03)은 엔진(F05) 몫이다. 여기서는 우선순위를 인자로 받고,
결과만 돌려준다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from mas_sandbox.core.actions import Action, ActionType, Outcome, precondition_failure
from mas_sandbox.core.models import (
    AgentStatus,
    Position,
    Resource,
    TileType,
    WorldSpec,
    WorldState,
)


class WorldView:
    """월드 상태를 그대로 보는 `LocalView`. 시야 제한이 없고 점유는 다른 ACTIVE Agent만 본다."""

    def __init__(self, spec: WorldSpec, state: WorldState, agent_id: str) -> None:
        agent = state.agent(agent_id)  # 없는 Agent면 KeyError
        self._spec = spec
        self._state = state
        self._position = agent.position
        self._energy = agent.energy
        # EXTRACTED·EXHAUSTED·TIMED_OUT은 Tick 시작 상태에 이미 비활성이므로 막지 않는다(DD-04).
        self._occupied = frozenset(
            a.position
            for a in state.agents
            if a.status is AgentStatus.ACTIVE and a.agent_id != agent_id
        )

    def self_position(self) -> Position:
        return self._position

    def self_energy(self) -> int:
        return self._energy

    def max_energy(self) -> int:
        return self._spec.rules.max_energy

    def in_bounds(self, p: Position) -> bool:
        return self._spec.grid.in_bounds(p)

    def tile_at(self, p: Position) -> TileType:
        """`p`의 타일. 맵 밖이면 `IndexError`(`GridMap.tile_at`)."""
        return self._spec.grid.tile_at(p)

    def resource_at(self, p: Position) -> Resource | None:
        return self._state.resources.get(p)

    def is_occupied(self, p: Position) -> bool:
        return p in self._occupied


@dataclass(frozen=True)
class Resolution:
    """한 Agent의 판정 결과. 실패하면 `applied`는 WAIT이다(DD-06)."""

    submitted: Action
    applied: Action
    outcome: Outcome


_WAIT = Action.wait()


def resolve(
    spec: WorldSpec,
    state: WorldState,
    actions: Mapping[str, Action],
    priority: Sequence[str],
) -> dict[str, Resolution]:
    """Tick 시작 `state`에서 각 Agent 행동의 성공 여부와 실패 이유를 정한다.

    ① 정렬된 agent_id 순으로 `precondition_failure()`를 판정한다. ② 살아남은 MOVE를 목적지별로
    묶고, 둘 이상이면 `priority`에서 가장 앞선 Agent만 성공, 나머지는 `COLLISION_LOST`다.
    ③ 실패한 행동의 `applied`는 WAIT이다.

    `actions`의 키는 `state`의 ACTIVE Agent여야 하고, `priority`는 그 Agent를 모두 한 번씩
    담아야 한다(그 밖의 id가 더 있어도 된다). 어기면 `ValueError`. 행동을 내지 않은 ACTIVE
    Agent도 제자리를 점유한다. "ACTIVE Agent 전원이 정확히 한 번" 계약(DD-08)은 엔진 `step()`이
    검사한다. 결과는 agent_id 순 dict이고, `actions`의 삽입 순서는 결과에 닿지 않는다.
    """
    # 문자열 하나가 들어오면 글자 단위 id가 되므로 먼저 막는다(WorldSpec.agent_ids와 같은 규칙).
    if isinstance(priority, str):
        raise TypeError(f"priority는 agent_id의 시퀀스여야 한다: {priority!r}")
    active = set(state.active_ids())
    ordered_ids = sorted(actions)
    for agent_id in ordered_ids:
        if agent_id not in active:
            raise ValueError(f"ACTIVE Agent가 아닌 {agent_id!r}의 행동이 들어왔다")
        if not isinstance(actions[agent_id], Action):
            raise TypeError(f"{agent_id}의 행동이 Action이 아니다: {actions[agent_id]!r}")
    rank = {agent_id: i for i, agent_id in enumerate(priority)}
    if len(rank) != len(priority):
        raise ValueError(f"priority에 중복된 agent_id가 있다: {tuple(priority)}")
    if missing := [agent_id for agent_id in ordered_ids if agent_id not in rank]:
        raise ValueError(f"priority에 없는 Agent가 행동했다: {missing}")

    results: dict[str, Resolution] = {}
    contenders: dict[Position, list[str]] = {}
    for agent_id in ordered_ids:
        action = actions[agent_id]
        view = WorldView(spec, state, agent_id)
        failure = precondition_failure(view, action)
        if failure is not None:
            results[agent_id] = Resolution(action, _WAIT, failure)
        elif action.type is ActionType.MOVE:
            assert action.direction is not None  # Action 생성자가 보장한다.
            target = view.self_position().moved(action.direction)
            contenders.setdefault(target, []).append(agent_id)
        else:
            results[agent_id] = Resolution(action, action, Outcome.SUCCESS)

    for agent_ids in contenders.values():
        winner = min(agent_ids, key=rank.__getitem__)
        for agent_id in agent_ids:
            action = actions[agent_id]
            if agent_id == winner:
                results[agent_id] = Resolution(action, action, Outcome.SUCCESS)
            else:
                results[agent_id] = Resolution(action, _WAIT, Outcome.COLLISION_LOST)

    return {agent_id: results[agent_id] for agent_id in ordered_ids}
