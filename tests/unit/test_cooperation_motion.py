from dataclasses import replace
from pathlib import Path

from mas_sandbox.core.communication import RadioLimits, RadioState
from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Direction, Position
from mas_sandbox.policies.cooperation_motion import move
from mas_sandbox.runner.cooperation import CooperationDecision, advance
from mas_sandbox.scenarios.cooperation_maps import parse_world

MAP = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


def test_fixed_map_delivery_without_messages() -> None:
    spec, state = parse_world(MAP.read_text())
    radio = RadioState()

    def policy(v: PolicyInput) -> CooperationDecision:
        goal = {"A": "GATHER", "B": "SUPPORT", "C": "WAIT"}[v.agent_id]
        return CooperationDecision(move(v, goal, v.cargo, {}, 42))

    for _ in range(5):
        frame = advance(
            spec, state, radio, dict.fromkeys("ABC", policy), RadioLimits(enabled=False)
        )
        state, radio = frame.state, frame.radio
    assert state.reason == "DELIVERED"


def test_exploration_moves_and_supply_collects() -> None:
    spec, state = parse_world(MAP.read_text())
    frame = advance(
        spec,
        state,
        RadioState(),
        dict.fromkeys("ABC", lambda v: CooperationDecision()),
        RadioLimits(),
    )
    view = frame.views["A"]
    assert isinstance(move(view, "EXPLORE", None, {}, 42), Direction)
    assert (
        move(replace(view, supplies=(view.position,)), "SUPPLY", view.position, {}, 42) == "COLLECT"
    )
    assert move(view, "WAIT", None, {}, 42) == "WAIT"
    assert move(view, "GATHER", Position(99, 99), {}, 42) != "WAIT"


def test_common_carry_ignores_private_visits_and_goal() -> None:
    spec, state = parse_world(MAP.read_text())
    policies = dict.fromkeys("ABC", lambda v: CooperationDecision())
    first = advance(spec, state, RadioState(), policies, RadioLimits())
    a = replace(first.views["A"], position=Position(2, 2), partner="B")
    b = replace(first.views["B"], partner="A")
    from mas_sandbox.core.observation import AgentView

    a = replace(a, peers=(AgentView("B", b.position),))
    b = replace(b, peers=(AgentView("A", a.position),))
    # Rebuild their visibility at the actual carrier positions.
    from mas_sandbox.core.observation import TileView

    a = replace(
        a,
        tiles=tuple(
            TileView(Position(x, y), t)
            for y, row in enumerate(spec.grid.tiles)
            for x, t in enumerate(row)
            if abs(x - a.position.x) + abs(y - a.position.y) <= 3
        ),
    )
    assert (
        move(a, "CARRY", None, {}, 42)
        == move(b, "CARRY", None, {Position(3, 2): 99}, 42)
        == Direction.E
    )
    assert move(replace(a, peers=()), "CARRY", None, {}, 42) == "RELEASE"

    assert (
        move(a, "CARRY", Position(0, 2), {}, 42)
        == move(b, "CARRY", Position(0, 2), {}, 42)
        == Direction.W
    )
