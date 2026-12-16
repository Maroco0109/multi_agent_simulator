"""Tick 엔진(F05, PLAN §5.4·§5.5). 상태 전이 순서는 DD-03, 비활성 처리는 DD-04, 입력 계약은 DD-08.

`step()`은 `(spec, state, actions)`의 순수 함수다. 관측 생성과 정책 호출은 Runner(F07) 몫이고,
엔진은 이미 정해진 행동만 받는다. 판정(F03 `resolve()`)은 Tick 시작 상태 하나를 기준으로 하고,
그 결과를 Agent마다 아래 순서로 적용한다(DD-03).

1. 행동 효과: MOVE 성공이면 위치 변경, COLLECT 성공이면 스택 1 감소 후 SUPPLY는 상한까지 회복,
   LOOT는 인벤토리 +1. EXTRACT 성공이면 EXTRACTED로 바꾸고 여기서 끝낸다(에너지 소모 없음).
2. `energy -= energy_per_tick`
3. `energy <= 0`이면 `energy = 0`, EXHAUSTED
4. `t == max_ticks`이고 아직 ACTIVE면 TIMED_OUT

비활성이 된 Agent는 이 Tick이 끝난 뒤부터 점유에서 빠진다(DD-04). 같은 Tick의 판정은 이미 Tick
시작 상태로 끝났으므로 따로 처리할 것이 없다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal, assert_never

from mas_sandbox.core.actions import Action, ActionType, Outcome
from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Position,
    Resource,
    ResourceType,
    TileType,
    WorldSpec,
    WorldState,
    yx_key,
)
from mas_sandbox.core.resolver import resolve
from mas_sandbox.core.rng import derive_seed

TerminationReason = Literal["ALL_INACTIVE", "MAX_TICKS"]


@dataclass(frozen=True)
class AgentTickRecord:
    """이 Tick을 ACTIVE로 시작한 Agent 하나의 기록. 실패한 행동은 `applied`가 WAIT이다(DD-06)."""

    agent_id: str
    submitted: Action
    applied: Action
    outcome: Outcome
    position_before: Position
    position_after: Position
    energy_before: int
    energy_after: int
    inventory_before: int
    inventory_after: int
    status_after: AgentStatus
    collected: ResourceType | None


@dataclass(frozen=True)
class ResourceChange:
    """COLLECT 성공으로 줄어든 자원 스택. `amount_after == 0`이면 상태에서 지워졌다(DD-15)."""

    position: Position
    type: ResourceType
    amount_before: int
    amount_after: int


@dataclass(frozen=True)
class TickResult:
    """Tick 하나의 결과. `state.tick == tick`이고 `checksum`은 그 상태의 체크섬(DD-13)이다.

    `records`는 이 Tick을 ACTIVE로 시작한 Agent만 agent_id 순으로, `resource_changes`는 `(y, x)`
    순으로 담는다. `state`가 `WorldState`라서 `hash()`는 쓸 수 없고 `==` 비교는 된다.
    """

    tick: int
    priority: tuple[str, ...]
    records: tuple[AgentTickRecord, ...]
    resource_changes: tuple[ResourceChange, ...]
    state: WorldState
    checksum: str
    terminated: bool
    termination_reason: TerminationReason | None


def collision_priority(spec: WorldSpec, tick: int) -> tuple[str, ...]:
    """Tick `tick`의 충돌 우선순위(DD-07). 앞쪽이 높다.

    전체 agent_id(비활성 포함)를 `(derive_seed(collision_seed, tick, agent_id), agent_id)`
    오름차순으로 정렬한다. 상태·충돌 이력과 무관하게 `(collision_seed, tick)`만으로 정해진다.
    """
    return tuple(
        sorted(
            spec.agent_ids,
            key=lambda agent_id: (derive_seed(spec.collision_seed, tick, agent_id), agent_id),
        )
    )


_last_static: tuple[WorldSpec, str] | None = None


def _static_hash(spec: WorldSpec) -> str:
    """직전에 받은 spec과 같은 객체면 저장해 둔 `static_hash`를 돌려준다.

    에피소드 동안 같은 spec 객체로 매 Tick 부르므로 실제 계산은 에피소드마다 한 번이다. 값(`==`)이
    아니라 객체 동일성으로 비교한다. 값 비교 캐시는 `True == 1`처럼 같다고 판정되지만 정규화 JSON이
    다른 spec에 앞서 계산한 해시를 돌려줄 수 있고, 매번 격자 400칸을 해시하는 비용(약 12µs)도 든다.
    결과에 닿지 않는 메모라 스레드 경합이 나도 다시 계산할 뿐이다.
    """
    global _last_static
    cached = _last_static
    if cached is not None and cached[0] is spec:
        return cached[1]
    value = static_hash(spec)
    _last_static = (spec, value)
    return value


def _check_inputs(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> None:
    """DD-08 입력 계약과 진행 가능 여부. 어기면 프로그래밍 오류라 `ValueError`·`TypeError`."""
    state_ids = tuple(a.agent_id for a in state.agents)
    if state_ids != spec.agent_ids:
        raise ValueError(f"상태의 Agent {state_ids}가 spec.agent_ids {spec.agent_ids}와 다르다")
    max_ticks = spec.rules.max_ticks
    if state.tick >= max_ticks:
        raise ValueError(f"tick {state.tick}에서 이미 max_ticks({max_ticks})에 도달했다")
    active = state.active_ids()
    if not active:
        raise ValueError(f"tick {state.tick}에 ACTIVE Agent가 없다(에피소드가 이미 끝났다)")
    # 판정과 COLLECT 적용은 "ACTIVE Agent는 서로 다른 통과 가능한 칸에 있다"를 전제한다.
    # 손상된 기록에서 만든 상태가 엉뚱한 칸의 자원을 줄이기 전에 여기서 멈춘다.
    seen: set[Position] = set()
    for agent in state.agents:
        if agent.status is not AgentStatus.ACTIVE:
            continue
        p = agent.position
        if not spec.grid.in_bounds(p) or spec.grid.tile_at(p) is TileType.WALL:
            raise ValueError(f"ACTIVE Agent {agent.agent_id}가 통과할 수 없는 칸 {p}에 있다")
        if p in seen:
            raise ValueError(f"ACTIVE Agent 둘 이상이 같은 칸 {p}에 있다")
        seen.add(p)
    # 키를 정렬해서 보므로 메시지와 검사 결과가 맵 삽입 순서에 기대지 않는다(DD-08).
    keys = sorted(actions)
    if missing := sorted(set(active) - set(keys)):
        raise ValueError(f"ACTIVE Agent의 행동이 없다: {missing}")
    if extra := [k for k in keys if k not in active]:
        raise ValueError(f"ACTIVE Agent가 아닌 id의 행동이 들어왔다: {extra}")
    for agent_id in keys:
        if not isinstance(actions[agent_id], Action):
            raise TypeError(f"{agent_id}의 행동이 Action이 아니다: {actions[agent_id]!r}")


def step(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
    """Tick `t = state.tick + 1`을 처리한다.

    `actions`는 정확히 ACTIVE Agent 집합을 키로 가져야 한다(DD-08). 빠지거나 비활성·모르는 id가
    있으면 `ValueError`, 값이 `Action`이 아니면 `TypeError`다. 이미 끝난 상태(`tick ==
    max_ticks` 또는 ACTIVE 없음), `spec.agent_ids`와 Agent 구성이 다른 상태, ACTIVE Agent가
    벽·맵 밖에 있거나 같은 칸에 겹친 상태도 `ValueError`다.
    순회는 항상 agent_id 순이라 `actions`의 삽입 순서는 결과에 닿지 않는다.

    종료 판정: `t == max_ticks`이면 `MAX_TICKS`(이때 남은 ACTIVE는 이미 TIMED_OUT이고, 전원이
    탈출·소진했어도 `MAX_TICKS`), 아니고 ACTIVE가 없으면 `ALL_INACTIVE`.
    """
    _check_inputs(spec, state, actions)
    rules = spec.rules
    t = state.tick + 1
    priority = collision_priority(spec, t)
    resolutions = resolve(spec, state, actions, priority)

    resources: dict[Position, Resource] = dict(state.resources)
    changes: list[ResourceChange] = []
    records: list[AgentTickRecord] = []
    agents: list[AgentState] = []
    for before in state.agents:
        if before.status is not AgentStatus.ACTIVE:
            agents.append(before)  # 비활성 Agent는 행동하지 않고 그대로 남는다(DD-04).
            continue
        resolution = resolutions[before.agent_id]
        applied = resolution.applied
        position, energy, inventory = before.position, before.energy, before.inventory
        status = AgentStatus.ACTIVE
        collected: ResourceType | None = None

        # 1. 행동 효과. 실패한 행동은 applied가 WAIT이라 효과가 없다.
        match applied.type:
            case ActionType.MOVE:
                assert applied.direction is not None  # Action 생성자가 보장한다.
                position = position.moved(applied.direction)
            case ActionType.COLLECT:
                resource = resources[position]
                remaining = resource.amount - 1
                changes.append(ResourceChange(position, resource.type, resource.amount, remaining))
                if remaining > 0:
                    resources[position] = replace(resource, amount=remaining)
                else:
                    del resources[position]  # 다 쓴 스택은 상태에서 지운다(DD-15).
                collected = resource.type
                if resource.type is ResourceType.SUPPLY:
                    energy = min(energy + rules.supply_gain, rules.max_energy)
                else:
                    inventory += 1
            case ActionType.EXTRACT:
                status = AgentStatus.EXTRACTED  # 에너지 소모 없이 여기서 끝난다.
            case ActionType.WAIT:
                pass
            case _:
                assert_never(applied.type)

        if status is AgentStatus.ACTIVE:
            energy -= rules.energy_per_tick  # 2. 기본 소모
            if energy <= 0:  # 3. 소진
                energy = 0
                status = AgentStatus.EXHAUSTED
            elif t == rules.max_ticks:  # 4. 시간 초과
                status = AgentStatus.TIMED_OUT

        after = AgentState(before.agent_id, position, energy, inventory, status)
        agents.append(after)
        records.append(
            AgentTickRecord(
                agent_id=before.agent_id,
                submitted=resolution.submitted,
                applied=applied,
                outcome=resolution.outcome,
                position_before=before.position,
                position_after=position,
                energy_before=before.energy,
                energy_after=energy,
                inventory_before=before.inventory,
                inventory_after=inventory,
                status_after=status,
                collected=collected,
            )
        )

    new_state = WorldState(tick=t, agents=tuple(agents), resources=resources)
    reason: TerminationReason | None
    if t == rules.max_ticks:
        reason = "MAX_TICKS"
    elif not new_state.active_ids():
        reason = "ALL_INACTIVE"
    else:
        reason = None
    return TickResult(
        tick=t,
        priority=priority,
        records=tuple(records),
        resource_changes=tuple(sorted(changes, key=lambda c: yx_key(c.position))),
        state=new_state,
        checksum=state_checksum(_static_hash(spec), new_state),
        terminated=reason is not None,
        termination_reason=reason,
    )
