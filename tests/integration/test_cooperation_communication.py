from dataclasses import replace
from itertools import permutations
from pathlib import Path

import pytest

from mas_sandbox.core.communication import Proposal, RadioLimits, RadioState
from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Direction, Position
from mas_sandbox.runner.cooperation import CooperationDecision, advance
from mas_sandbox.scenarios.cooperation_maps import parse_world

MAP = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


def discover(view: PolicyInput) -> CooperationDecision:
    if view.cargo is None:
        return CooperationDecision()
    return CooperationDecision(
        messages=(Proposal(view.agent_id, view.tick, "DISCOVERY", view.tick, view.cargo),)
    )


def test_delivery_waits_for_next_tick_and_order_is_irrelevant() -> None:
    spec, state = parse_world(MAP.read_text())
    policies = dict.fromkeys("ABC", discover)
    first = advance(spec, state, RadioState(), policies, RadioLimits())
    reverse = advance(
        spec, state, RadioState(), policies, RadioLimits(), call_order=("C", "B", "A")
    )
    assert first == reverse
    assert all(not view.inbox for view in first.views.values())
    assert first.radio.sent_count == 2
    assert first.radio.received_count == 0
    second = advance(spec, first.state, first.radio, policies, RadioLimits())
    assert len(second.views["C"].inbox) == 2
    assert second.radio.received_count == 4


def test_hidden_world_is_absent_from_observation() -> None:
    spec, state = parse_world(MAP.read_text())
    policies = dict.fromkeys("ABC", lambda view: CooperationDecision())
    first = advance(spec, state, RadioState(), policies, RadioLimits())
    assert first.views["C"].cargo is None
    assert first.views["A"].peers[0].agent_id == "B"
    assert "C" not in [peer.agent_id for peer in first.views["A"].peers]
    changed = replace(
        state, agents=(*state.agents[:2], replace(state.agents[2], position=Position(8, 4)))
    )
    second = advance(spec, changed, RadioState(), policies, RadioLimits())
    assert first.views["A"] == second.views["A"]


def test_departure_precedes_observation_and_delivery() -> None:
    spec, state = parse_world(MAP.read_text())
    policies = dict.fromkeys("ABC", discover)
    first = advance(spec, state, RadioState(), policies, RadioLimits())
    second = advance(spec, first.state, first.radio, policies, RadioLimits(), departures=("B",))
    assert set(second.views) == {"A", "C"}
    assert not second.views["A"].peers
    assert second.radio.received_count == 3
    assert len(second.views["C"].inbox) == 2


def test_disabled_communication_and_invalid_order() -> None:
    spec, state = parse_world(MAP.read_text())
    policies = dict.fromkeys("ABC", discover)
    first = advance(spec, state, RadioState(), policies, RadioLimits(enabled=False))
    second = advance(spec, first.state, first.radio, policies, RadioLimits(enabled=False))
    assert second.radio.sent_count == second.radio.received_count == 0
    assert all(v.messages_left == 0 and not v.inbox for v in second.views.values())
    with pytest.raises(ValueError, match="호출 순서"):
        advance(spec, state, RadioState(), policies, RadioLimits(), call_order=("A", "A", "B"))


def test_all_call_orders_and_radio_off_preserve_physics() -> None:
    spec, start = parse_world(MAP.read_text())

    def move(view: PolicyInput) -> CooperationDecision:
        decision = discover(view)
        if view.agent_id == "C" or (view.agent_id == "B" and view.tick == 1):
            return decision
        return replace(decision, command="LINK" if view.tick == 2 else Direction.E)

    policies = dict.fromkeys("ABC", move)
    baseline = []
    state, radio = start, RadioState()
    for _ in range(5):
        frame = advance(spec, state, radio, policies, RadioLimits())
        baseline.append(frame)
        state, radio = frame.state, frame.radio
    assert state.reason == "DELIVERED"
    for order in permutations("ABC"):
        for enabled in (True, False):
            state, radio = start, RadioState()
            for expected in baseline:
                frame = advance(
                    spec, state, radio, policies, RadioLimits(enabled=enabled), call_order=order
                )
                assert frame.state == expected.state
                if enabled:
                    assert frame == expected
                else:
                    assert not frame.radio.pending and not frame.radio.sent_bytes
                state, radio = frame.state, frame.radio
