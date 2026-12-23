"""CO-03 동시 관측·정책 호출·지연 통신·운송 전이를 연결한다."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from time import perf_counter_ns
from types import MappingProxyType

from mas_sandbox.core.communication import RadioLimits, RadioState, begin_tick, broadcast
from mas_sandbox.core.cooperation import CooperationDecision as CooperationDecision
from mas_sandbox.core.cooperation import PolicyInput, RoleRule
from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import AgentView, TileView
from mas_sandbox.core.transport import (
    TransportResult,
    TransportSpec,
    TransportState,
    step,
    withdraw,
)
from mas_sandbox.policies.cooperation import CooperationAgent
from mas_sandbox.scenarios.cooperation import CooperationConfig

type CooperationPolicy = Callable[[PolicyInput], CooperationDecision]


@dataclass(frozen=True)
class CooperationFrame:
    state: TransportState
    radio: RadioState
    views: Mapping[str, PolicyInput]
    decisions: Mapping[str, CooperationDecision]
    departures: tuple[str, ...] = ()
    result: TransportResult | None = None


def role_rule(group: str) -> RoleRule:
    rules: dict[str, RoleRule] = {
        "A": "AUTONOMOUS",
        "B": "AUTONOMOUS",
        "C": "FIXED",
        "D": "AUCTION",
        "E": "REASSIGN",
        "F": "REASSIGN",
    }
    if group not in rules:
        raise ValueError("실험군은 A~F 중 하나여야 한다")
    return rules[group]


def make_team(
    group: str, config: CooperationConfig, seed: int
) -> tuple[dict[str, CooperationAgent], RadioLimits]:
    """한 판의 독립 정책 세 개와 해당 실험군의 통신 한도를 만든다."""
    rule = role_rule(group)
    team = {
        seat: CooperationAgent(rule, seed, config.bid_ticks, config.lease_ticks) for seat in "ABC"
    }
    return team, config.radio_limits(enabled=group != "A", unlimited=group == "F")


@dataclass(frozen=True)
class Turn:
    state: TransportState
    radio: RadioState
    views: dict[str, PolicyInput]
    departures: tuple[str, ...]


def observe(
    spec: TransportSpec,
    state: TransportState,
    radio: RadioState,
    limits: RadioLimits,
    departures: tuple[str, ...],
) -> Turn:
    """실행과 재생이 공유하는 이탈·수신·시야 처리."""
    if state.reason:
        raise ValueError("종료된 협력 에피소드")
    removed = []
    for agent_id in sorted(set(departures)):
        after = withdraw(state, agent_id)
        if after is not state:
            removed.append(agent_id)
        state = after
    if state.reason:
        return Turn(state, radio, {}, tuple(removed))
    active = tuple(sorted(a.agent_id for a in state.agents))
    tick = state.tick + 1
    radio = begin_tick(radio, tick, active)
    views = {}
    for a in sorted(state.agents, key=lambda a: a.agent_id):

        def visible(p: Position, origin: Position = a.position) -> bool:
            return abs(origin.x - p.x) + abs(origin.y - p.y) <= spec.rules.vision_radius

        tiles = tuple(
            TileView(Position(x, y), spec.grid.tiles[y][x])
            for y in range(
                max(0, a.position.y - spec.rules.vision_radius),
                min(spec.grid.height, a.position.y + spec.rules.vision_radius + 1),
            )
            for x in range(
                max(0, a.position.x - spec.rules.vision_radius),
                min(spec.grid.width, a.position.x + spec.rules.vision_radius + 1),
            )
            if visible(Position(x, y))
        )
        partner = (
            next((name for name in state.pair if name != a.agent_id), None)
            if (state.pair and a.agent_id in state.pair)
            else None
        )
        views[a.agent_id] = PolicyInput(
            tick=tick,
            agent_id=a.agent_id,
            position=a.position,
            energy=a.energy,
            tiles=tiles,
            peers=tuple(
                AgentView(b.agent_id, b.position)
                for b in state.agents
                if b.agent_id != a.agent_id and visible(b.position)
            ),
            supplies=tuple(p for p in state.supplies if visible(p)),
            cargo=state.cargo if visible(state.cargo) else None,
            partner=partner,
            memory=(),
            inbox=radio.inbox(a.agent_id),
            role_rule="AUTONOMOUS",
            assignment=None,
            messages_left=radio.remaining(a.agent_id, limits),
            vision_radius=spec.rules.vision_radius,
            choices=("CARRY",) if partner else ("EXPLORE", "SUPPORT", "GATHER", "SUPPLY", "WAIT"),
        )
    return Turn(state, radio, views, tuple(removed))


def resolve_turn(
    spec: TransportSpec,
    turn: Turn,
    decisions: Mapping[str, CooperationDecision],
    limits: RadioLimits,
) -> CooperationFrame:
    """확정된 제안과 행동만으로 통신과 운송을 재계산한다."""
    if turn.views.keys() != decisions.keys():
        raise ValueError("관측과 행동 좌석 불일치")
    views = MappingProxyType(turn.views)
    recorded = MappingProxyType(dict(decisions))
    if turn.state.reason:
        return CooperationFrame(turn.state, turn.radio, views, recorded, turn.departures)
    radio = broadcast(
        turn.radio, limits, views, {name: d.messages for name, d in decisions.items()}
    )
    result = step(spec, turn.state, {name: d.command for name, d in decisions.items()})
    return CooperationFrame(result.state, radio, views, recorded, turn.departures, result)


def advance(
    spec: TransportSpec,
    state: TransportState,
    radio: RadioState,
    policies: Mapping[str, CooperationPolicy],
    limits: RadioLimits,
    *,
    departures: tuple[str, ...] = (),
    call_order: tuple[str, ...] | None = None,
    on_decision_ns: Callable[[str, int], None] | None = None,
) -> CooperationFrame:
    """모든 입력을 먼저 만든다. 전달한 정책은 각자 상태를 독립적으로 관리해야 한다."""
    turn = observe(spec, state, radio, limits, departures)
    if turn.state.reason:
        return resolve_turn(spec, turn, {}, limits)
    active = tuple(sorted(turn.views))
    order = active if call_order is None else call_order
    if len(order) != len(active) or set(order) != set(active):
        raise ValueError("정책 호출 순서는 모든 생존자를 한 번씩 포함해야 한다")
    if set(active) - policies.keys():
        raise ValueError("생존자의 정책이 없다")
    views = turn.views
    for name in active:
        policy = policies[name]
        if isinstance(policy, CooperationAgent):
            views[name] = policy.prepare(views[name])
    decisions = {}
    for name in order:
        start = perf_counter_ns() if on_decision_ns else 0
        decisions[name] = policies[name](views[name])
        if on_decision_ns:
            on_decision_ns(name, perf_counter_ns() - start)
    frame = resolve_turn(spec, turn, decisions, limits)
    radio = frame.radio
    for message in radio.pending:
        sender = policies[message.sender]
        if isinstance(sender, CooperationAgent):
            sender.confirm(message)
    for rejection in radio.rejections:
        sender = policies[rejection.sender]
        if isinstance(sender, CooperationAgent) and sender.auction:
            sender.auction.rejected(decisions[rejection.sender].messages[0])
    return frame
