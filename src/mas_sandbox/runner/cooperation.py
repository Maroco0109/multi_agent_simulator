"""CO-03 동시 관측·정책 호출·지연 통신·운송 전이를 연결한다."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from mas_sandbox.core.communication import RadioLimits, RadioState, begin_tick, broadcast
from mas_sandbox.core.cooperation import CooperationDecision as CooperationDecision
from mas_sandbox.core.cooperation import PolicyInput, RoleRule
from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import AgentView, TileView
from mas_sandbox.core.transport import TransportSpec, TransportState, step, withdraw
from mas_sandbox.policies.cooperation import CooperationAgent
from mas_sandbox.scenarios.cooperation import CooperationConfig

type CooperationPolicy = Callable[[PolicyInput], CooperationDecision]


@dataclass(frozen=True)
class CooperationFrame:
    state: TransportState
    radio: RadioState
    views: Mapping[str, PolicyInput]
    decisions: Mapping[str, CooperationDecision]


def make_team(
    group: str, config: CooperationConfig, seed: int
) -> tuple[dict[str, CooperationAgent], RadioLimits]:
    """한 판의 독립 정책 세 개와 해당 실험군의 통신 한도를 만든다."""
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
    team = {
        seat: CooperationAgent(rules[group], seed, config.bid_ticks, config.lease_ticks)
        for seat in "ABC"
    }
    return team, config.radio_limits(enabled=group != "A", unlimited=group == "F")


def advance(
    spec: TransportSpec,
    state: TransportState,
    radio: RadioState,
    policies: Mapping[str, CooperationPolicy],
    limits: RadioLimits,
    *,
    departures: tuple[str, ...] = (),
    call_order: tuple[str, ...] | None = None,
) -> CooperationFrame:
    """모든 입력을 먼저 만든다. 전달한 정책은 각자 상태를 독립적으로 관리해야 한다."""
    if state.reason:
        raise ValueError("종료된 협력 에피소드")
    for agent_id in sorted(set(departures)):
        state = withdraw(state, agent_id)
    if state.reason:
        return CooperationFrame(state, radio, MappingProxyType({}), MappingProxyType({}))
    active = tuple(sorted(a.agent_id for a in state.agents))
    order = active if call_order is None else call_order
    if len(order) != len(active) or set(order) != set(active):
        raise ValueError("정책 호출 순서는 모든 생존자를 한 번씩 포함해야 한다")
    if set(active) - policies.keys():
        raise ValueError("생존자의 정책이 없다")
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
        policy = policies[a.agent_id]
        if isinstance(policy, CooperationAgent):
            views[a.agent_id] = policy.prepare(views[a.agent_id])
    decisions = {name: policies[name](views[name]) for name in order}
    radio = broadcast(radio, limits, views, {name: d.messages for name, d in decisions.items()})
    for message in radio.pending:
        sender = policies[message.sender]
        if isinstance(sender, CooperationAgent):
            sender.confirm(message)
    for rejection in radio.rejections:
        sender = policies[rejection.sender]
        if isinstance(sender, CooperationAgent) and sender.auction:
            sender.auction.rejected(decisions[rejection.sender].messages[0])
    result = step(spec, state, {name: d.command for name, d in decisions.items()})
    return CooperationFrame(
        result.state, radio, MappingProxyType(views), MappingProxyType(decisions)
    )
