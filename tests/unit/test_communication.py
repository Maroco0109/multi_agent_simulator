"""CO-03 실제 수신 수, 발신 제한, 정보 출처 및 만료 경계."""

from dataclasses import replace

import pytest

from mas_sandbox.core.communication import (
    Proposal,
    RadioLimits,
    RadioState,
    begin_tick,
    broadcast,
    wire_bytes,
)
from mas_sandbox.core.cooperation import PolicyInput, information_board
from mas_sandbox.core.models import Position, TileType
from mas_sandbox.core.observation import TileView
from mas_sandbox.scenarios.cooperation import CooperationConfig

CARGO = Position(2, 2)
EXIT = Position(4, 1)
FOUND = Proposal("A", 1, "DISCOVERY", 1, CARGO)
LIMITS = RadioLimits()


def send(
    state: RadioState, proposals: dict[str, tuple[Proposal, ...]], limits: RadioLimits = LIMITS
) -> RadioState:
    tick = state.tick + 1
    state = begin_tick(state, tick, ("C", "A", "B"))
    views = {
        name: PolicyInput(
            tick,
            name,
            Position(1, 2),
            90,
            (TileView(EXIT, TileType.EXIT),),
            (),
            (),
            CARGO,
            None,
            (),
            state.inbox(name),
            "AUTONOMOUS",
            None,
            state.remaining(name, limits),
            ("WAIT",),
        )
        for name in "ABC"
    }
    return broadcast(state, limits, views, proposals)


def test_expiry_and_exact_delivery_counts() -> None:
    first = send(RadioState(), {"A": (FOUND,)}, RadioLimits(ttl=3))
    assert first.received_count == 0 and first.sent_count == 1
    second = send(first, {})
    assert not second.inbox("A") and second.received_count == 2
    assert second.inbox("C") == second.inbox("B") == first.pending
    third = send(second, {})
    assert third.inbox("C") and third.received_count == 2
    fourth = send(third, {})
    assert not fourth.inbox("C") and fourth.received_count == 2


@pytest.mark.parametrize(
    ("proposal", "reason"),
    [
        (replace(FOUND, sender="B"), "FORGED"),
        (replace(FOUND, target=Position(9, 9)), "UNVERIFIED"),
        (replace(FOUND, target="arbitrary text"), "UNVERIFIED"),
        (replace(FOUND, bid=1), "UNVERIFIED"),
        (replace(FOUND, kind="BID", bid=1), "UNVERIFIED"),
        (replace(FOUND, kind="ASSIGN", target="B"), "UNVERIFIED"),
        (replace(FOUND, kind="RELEASE", target="A"), "UNVERIFIED"),
        (replace(FOUND, observed_tick=2), "UNVERIFIED"),
        (replace(FOUND, sequence=-1), "INVALID"),
    ],
)
def test_false_report_does_not_consume_budget(proposal: Proposal, reason: str) -> None:
    result = send(RadioState(), {"A": (proposal, FOUND)})
    assert [r.reason for r in result.rejections] == [reason]
    assert result.sent_count == 1 and result.remaining("A", LIMITS) == 19


def test_exact_wire_limit_and_short_ttl() -> None:
    sent = send(RadioState(), {"A": (FOUND,)})
    size = wire_bytes(sent.pending[0])
    assert size == sent.sent_bytes <= 256
    assert send(RadioState(), {"A": (FOUND,)}, RadioLimits(max_bytes=size)) == sent
    for limits, reason in [
        (RadioLimits(max_bytes=size - 1), "TOO_LARGE"),
        (RadioLimits(ttl=1), "EXPIRED"),
    ]:
        denied = send(RadioState(), {"A": (FOUND,)}, limits)
        assert denied.rejections[0].reason == reason
        assert not denied.pending and denied.sent_bytes == 0


def test_sender_quotas_are_independent() -> None:
    for unlimited in (False, True):
        limits = CooperationConfig().radio_limits(unlimited=unlimited)
        state = RadioState()
        for tick in range(1, 22):
            p = replace(FOUND, sequence=tick, observed_tick=tick)
            state = send(
                state,
                {"A": (p, replace(p, sequence=tick + 1)), "B": (replace(p, sender="B"),)},
                limits,
            )
            if tick <= 20 or unlimited:
                assert [r.reason for r in state.rejections] == ["TICK_LIMIT"]
        assert state.sent_count == (42 if unlimited else 40)
        assert state.remaining("A", limits) == (None if unlimited else 0)
        if not unlimited:
            assert not state.pending and state.rejections[0].reason == "EPISODE_LIMIT"
            assert send(state, {}, limits).received_count == 80


def test_duplicate_and_stage_guards() -> None:
    first = send(RadioState(), {"A": (FOUND, FOUND)})
    assert first.rejections[0].reason == "DUPLICATE"
    second = send(first, {"A": (replace(FOUND, observed_tick=2),)})
    assert second.rejections[0].reason == "DUPLICATE" and not second.pending
    with pytest.raises(ValueError):
        begin_tick(first, 3, ("A", "B"))
    with pytest.raises(ValueError):
        broadcast(first, LIMITS, {}, {})


def test_board_prioritizes_recency_then_sender() -> None:
    first = send(RadioState(), {"B": (replace(FOUND, sender="B"),), "A": (FOUND,)})
    later = send(
        first,
        {
            "B": (replace(FOUND, sender="B", observed_tick=2, sequence=2),),
            "A": (replace(FOUND, target=EXIT, observed_tick=2, sequence=2),),
        },
    )
    assert information_board(tuple(reversed(later.inbox("C"))))[0].sender == "A"
    board = information_board(send(later, {}).inbox("C"))
    assert [(m.subject, m.sender) for m in board] == [("CARGO", "B"), ("EXIT", "A")]


def test_only_requester_can_assign_verified_bid() -> None:
    first = send(RadioState(), {"A": (replace(FOUND, kind="REQUEST"),)})
    bid = Proposal("B", 1, "BID", 2, CARGO, 1)
    second = send(first, {"B": (replace(bid, bid=999), bid)})
    assert second.pending[0].request == ("A", 1)
    assert second.rejections[0].reason == "UNVERIFIED"
    assignment = Proposal("A", 2, "ASSIGN", 3, "B")
    third = send(second, {"C": (replace(assignment, sender="C"),), "A": (assignment,)})
    assert len(third.pending) == 1 and third.pending[0].request == ("A", 1)
    assert third.rejections[0].sender == "C"
