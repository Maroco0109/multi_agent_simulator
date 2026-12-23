"""CO-02 중량 화물 한 개의 동시 전이. 예정 이탈은 관측 전에 처리한다."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from mas_sandbox.core.models import Direction, GridMap, Position, Rules, TileType
from mas_sandbox.core.rng import derive_seed

type Command = Direction | Literal["WAIT", "LINK", "RELEASE", "COLLECT"]
type Termination = Literal["DELIVERED", "TIMEOUT", "INSUFFICIENT_AGENTS"]


@dataclass(frozen=True)
class TransportSpec:
    grid: GridMap
    rules: Rules
    seed: int


@dataclass(frozen=True)
class Carrier:
    agent_id: str
    position: Position
    energy: int


@dataclass(frozen=True)
class TransportState:
    """agents에는 점유 중인 생존자만 둔다. 연결 중에도 cargo는 주 운반자 좌표다."""

    tick: int
    agents: tuple[Carrier, ...]
    cargo: Position
    supplies: tuple[Position, ...]
    pair: tuple[str, str] | None = None
    reason: Termination | None = None


@dataclass(frozen=True)
class TransportResult:
    state: TransportState
    blocked: tuple[str, ...]
    exhausted: tuple[str, ...]
    disagreed: bool


def withdraw(state: TransportState, agent_id: str) -> TransportState:
    """예정 이탈을 틱 시작 전에 적용한다. 이미 비활성이면 주입하지 않는다."""
    if state.reason is not None:
        return state
    remaining = tuple(a for a in state.agents if a.agent_id != agent_id)
    if len(remaining) == len(state.agents):
        return state
    return replace(
        state,
        agents=remaining,
        pair=None if agent_id in (state.pair or ()) else state.pair,
        reason="INSUFFICIENT_AGENTS" if len(remaining) < 2 else None,
    )


def _link(
    spec: TransportSpec, state: TransportState, commands: Mapping[str, Command]
) -> tuple[str, str] | None:
    lead = None
    helpers = []
    for agent in state.agents:
        if commands.get(agent.agent_id) != "LINK":
            continue
        p = agent.position
        if p == state.cargo:
            lead = agent.agent_id
        elif abs(p.x - state.cargo.x) + abs(p.y - state.cargo.y) == 1:
            helpers.append(agent.agent_id)
    if lead is None or not helpers:
        return None
    helper = min(
        helpers, key=lambda name: (derive_seed(spec.seed, "link", state.tick + 1, name), name)
    )
    return lead, helper


def _moves(
    grid: GridMap, state: TransportState, commands: Mapping[str, Command]
) -> tuple[dict[str, Position], tuple[str, ...], bool]:
    """대형은 단일 이동 단위다. 외부 점유 칸 또는 같은 목적지 경합은 이동을 막는다."""
    positions = {a.agent_id: a.position for a in state.agents}
    occupied = {p: name for name, p in positions.items()}
    units: list[tuple[str, ...]] = [(name,) for name in positions if name not in (state.pair or ())]
    if state.pair:
        units.append(state.pair)
    proposals: dict[tuple[str, ...], tuple[Position, ...]] = {}
    disagreed = False
    for unit in units:
        direction = commands.get(unit[0], "WAIT")
        if len(unit) == 2:
            second = commands.get(unit[1], "WAIT")
            if direction != second:
                disagreed = "RELEASE" not in (direction, second)
                continue
        if isinstance(direction, Direction):
            proposals[unit] = tuple(positions[name].moved(direction) for name in unit)

    blocked: list[str] = []
    for unit, targets in proposals.items():
        if any(
            not grid.in_bounds(p)
            or grid.tile_at(p) is TileType.WALL
            or (p in occupied and occupied[p] not in unit)
            or any(
                p in other_targets for other, other_targets in proposals.items() if other != unit
            )
            for p in targets
        ):
            blocked.extend(unit)
        else:
            positions.update(zip(unit, targets, strict=True))
    return positions, tuple(sorted(blocked)), disagreed


def step(
    spec: TransportSpec, state: TransportState, commands: Mapping[str, Command]
) -> TransportResult:
    """이탈 처리 후의 한 틱. 생략한 행동은 WAIT이고 해제 틱에는 대형이 이동하지 않는다."""
    if state.reason is not None:
        raise ValueError("종료된 협력 에피소드")
    if commands.keys() - {a.agent_id for a in state.agents}:
        raise ValueError("비활성 에이전트의 행동")
    for command in commands.values():
        if not isinstance(command, Direction) and command not in (
            "WAIT",
            "LINK",
            "RELEASE",
            "COLLECT",
        ):
            raise ValueError("알 수 없는 운송 행동")

    positions, blocked, disagreed = _moves(spec.grid, state, commands)
    pair = state.pair
    if pair is None:
        pair = _link(spec, state, commands)
    elif any(commands.get(name) == "RELEASE" for name in pair):
        pair = None
    cargo = positions[pair[0]] if pair else state.cargo
    delivered = pair is not None and spec.grid.tile_at(cargo) is TileType.EXIT

    rules = spec.rules
    supplies = list(state.supplies)
    survivors = []
    exhausted = []
    for a in state.agents:
        energy = a.energy
        if commands.get(a.agent_id) == "COLLECT" and a.position in supplies:
            supplies.remove(a.position)
            energy = min(rules.max_energy, energy + rules.supply_gain)
        energy -= rules.energy_per_tick
        if energy > 0:
            survivors.append(Carrier(a.agent_id, positions[a.agent_id], energy))
        else:
            exhausted.append(a.agent_id)
    if pair and any(name in exhausted for name in pair):
        pair = None
    tick = state.tick + 1
    reason: Termination | None = None
    if delivered:
        reason = "DELIVERED"
    elif len(survivors) < 2:
        reason = "INSUFFICIENT_AGENTS"
    elif tick >= rules.max_ticks:
        reason = "TIMEOUT"
    after = TransportState(tick, tuple(survivors), cargo, tuple(supplies), pair, reason)
    return TransportResult(after, blocked, tuple(exhausted), disagreed)
