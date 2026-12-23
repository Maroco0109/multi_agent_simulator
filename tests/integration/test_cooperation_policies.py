"""CO-04 실험군 비교와 실제 이탈 후 재배정."""

from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.cooperation import bid_cost
from mas_sandbox.core.models import Direction, Position, TileType
from mas_sandbox.core.observation import TileView
from mas_sandbox.runner.cooperation import CooperationFrame, advance, make_team
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world

MAP = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


def episode(
    group: str, *, reverse: bool = False, leave: bool = False, budget: int = 20
) -> list[CooperationFrame]:
    spec, state = parse_world(MAP.read_text())
    team, limits = make_team(group, CooperationConfig(messages_per_episode=budget), 42)
    frames = []
    radio = RadioState()
    while not state.reason:
        order = ("C", "A") if leave and state.tick >= 6 else ("C", "B", "A")
        frame = advance(
            spec,
            state,
            radio,
            team,
            limits,
            call_order=order if reverse else None,
            departures=("B",) if leave and state.tick == 6 else (),
        )
        frames.append(frame)
        state, radio = frame.state, frame.radio
    return frames


@pytest.mark.parametrize("group", list("ABCDEF"))
def test_determinism_and_delivery(group: str) -> None:
    frames = episode(group)
    assert frames == episode(group, reverse=True)
    assert frames[-1].state.reason == "DELIVERED"
    assert not any(f.radio.rejections for f in frames)
    assert all(d.goal in f.views[name].choices for f in frames for name, d in f.decisions.items())
    assert not frames[0].views["A"].memory
    assert frames[1].views["A"].memory == frames[0].views["A"].tiles
    assert (frames[-1].radio.sent_count == 0) == (group == "A")
    if group == "C":
        assert [d.role for d in frames[0].decisions.values()] == ["LEAD", "SUPPORT", "SCOUT"]


def test_reauction_after_actual_support_departure() -> None:
    initial = episode("D", leave=True)
    recovery = episode("E", leave=True)
    assert [f.decisions for f in initial[:6]] == [f.decisions for f in recovery[:6]]
    assert recovery[5].state.pair == ("A", "B")
    assert recovery[6].state.pair is None and recovery[6].state.cargo == recovery[5].state.cargo

    def winners(frames: list[CooperationFrame]) -> list[Position | str]:
        return [m.target for f in frames for m in f.radio.pending if m.kind == "ASSIGN"]

    assert winners(initial) == ["B"]
    assert winners(recovery) == ["B", "C"]
    assert recovery[-1].state.pair == ("A", "C")
    assert recovery[-1].state.reason == "DELIVERED"


def test_budget_exhaustion_still_allows_physical_delivery() -> None:
    frames = episode("E", budget=1)
    assert frames[-1].state.reason == "DELIVERED"
    assert all(n <= 1 for _, n in frames[-1].radio.counts)
    assert not any(f.radio.rejections for f in frames)


def test_bid_cost_accounts_for_detours_energy_and_existing_work() -> None:
    view = episode("A")[0].views["A"]
    start = Position(1, 1)
    target = Position(3, 1)
    view = replace(view, position=start, tiles=(TileView(Position(2, 1), TileType.WALL),))
    assert bid_cost(view, target) > 10000
    view = replace(
        view, memory=tuple(TileView(Position(x, 2), TileType.EMPTY) for x in range(1, 4))
    )
    assert bid_cost(view, target) == 4
    assert bid_cost(replace(view, energy=20, assignment="LEAD"), target) == 24


def test_lone_waiting_carrier_resumes_exploration() -> None:
    team, _ = make_team("A", CooperationConfig(), 42)
    view = episode("A")[1].views["A"]
    commands = [team["A"](replace(view, peers=(), tick=t)).command for t in range(1, 5)]
    assert commands[:3] == ["WAIT"] * 3
    assert isinstance(commands[-1], Direction)


def test_rejected_request_does_not_create_phantom_auction() -> None:
    spec, state = parse_world(MAP.read_text())
    team, limits = make_team("E", CooperationConfig(message_bytes=1), 42)
    frame = advance(spec, state, RadioState(), team, limits)
    assert frame.radio.rejections and not frame.radio.pending
    auction = team["A"].auction
    assert auction is not None and auction.request is None and auction.leader is None
