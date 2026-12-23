"""CO-02 동시 판정, 화물 보존과 종료 우선순위."""

from dataclasses import replace

import pytest

from mas_sandbox.core.models import Direction, GridMap, Position, Rules, TileType
from mas_sandbox.core.transport import (
    Carrier,
    Command,
    TransportSpec,
    TransportState,
    step,
    withdraw,
)

ORIGIN = Position(0, 0)
E = Direction.E
PAIRED = {"A": E, "B": E}


def world(*, wall: Position | None = None, exit_x: int = 4) -> TransportSpec:
    def tile(p: Position) -> TileType:
        if p == wall:
            return TileType.WALL
        return TileType.EXIT if p == Position(exit_x, 1) else TileType.EMPTY

    grid = GridMap(5, 4, tuple(tuple(tile(Position(x, y)) for x in range(5)) for y in range(4)))
    return TransportSpec(grid, Rules(200, 100, 100, 1, 20, 3), 42)


def start(energy: int = 10, third: Position = ORIGIN) -> TransportState:
    lead = Position(1, 1)
    return TransportState(
        0,
        (Carrier("A", lead, energy), Carrier("B", Position(1, 2), energy), Carrier("C", third, 50)),
        lead,
        (),
        ("A", "B"),
    )


def test_link_requires_both_and_adjacency() -> None:
    s = replace(start(), pair=None)
    cases: list[dict[str, Command]] = [{"A": "LINK"}, {"B": "LINK"}, {"A": "LINK", "C": "LINK"}]
    for commands in cases:
        assert step(world(), s, commands).state.pair is None
    moved = step(world(), s, PAIRED).state
    assert moved.cargo == s.cargo
    assert step(world(), s, {"A": "LINK", "B": "LINK"}).state.pair == ("A", "B")


def test_tie_is_independent_of_submission_order() -> None:
    s = replace(start(third=Position(2, 1)), pair=None)
    commands: dict[str, Command] = dict.fromkeys("ABC", "LINK")
    first = step(world(), s, commands).state
    assert first.pair in (("A", "B"), ("A", "C"))
    assert first == step(world(), s, dict(reversed(commands.items()))).state
    assert {step(replace(world(), seed=i), s, commands).state.pair for i in range(20)} == {
        ("A", "B"),
        ("A", "C"),
    }


@pytest.mark.parametrize("wall", [Position(2, 1), Position(2, 2)])
def test_either_wall_blocks_whole_pair(wall: Position) -> None:
    s = start()
    result = step(world(wall=wall), s, PAIRED)
    assert result.blocked == ("A", "B")
    assert result.state.cargo == s.cargo
    assert [a.position for a in result.state.agents] == [a.position for a in s.agents]
    assert [a.energy for a in result.state.agents] == [9, 9, 49]


def test_competing_or_occupied_cell_blocks_both() -> None:
    occupied = start(third=Position(2, 2))
    assert step(world(), occupied, PAIRED).blocked == ("A", "B")
    s = start(third=Position(3, 2))
    result = step(world(), s, {**PAIRED, "C": Direction.W})
    assert result.blocked == ("A", "B", "C")
    assert result.state.cargo == s.cargo


def test_can_follow_partner_into_vacated_cell_but_not_leave_grid() -> None:
    north = dict.fromkeys("AB", Direction.N)
    first = step(world(), start(), north).state
    assert first.cargo == Position(1, 0)
    assert first.agents[1].position == Position(1, 1)
    assert step(world(), first, north).blocked == ("A", "B")


def test_disagreement_release_and_relink() -> None:
    s = start()
    mismatch = step(world(), s, {"A": E, "B": Direction.N})
    assert mismatch.disagreed and mismatch.state.cargo == s.cargo
    assert mismatch.state.agents[1].energy == 9
    released = step(world(), mismatch.state, {"A": E, "B": "RELEASE"}).state
    assert released.pair is None and released.cargo == s.cargo
    assert step(world(), released, {"A": "LINK", "B": "LINK"}).state.pair == s.pair


@pytest.mark.parametrize("leaving", ["A", "B"])
def test_withdraw_before_action_and_recover(leaving: str) -> None:
    spec = world()
    s = step(spec, start(third=Position(3, 1)), PAIRED).state
    dropped = withdraw(s, leaving)
    assert dropped.tick == 1 and dropped.cargo == Position(2, 1)
    assert dropped.pair is None and withdraw(dropped, leaving) == dropped
    other = "B" if leaving == "A" else "A"
    with pytest.raises(ValueError):
        step(spec, dropped, {leaving: E})
    if leaving == "A":
        dropped = step(spec, dropped, {"B": Direction.N}).state
    recovered = step(spec, dropped, {other: "LINK", "C": "LINK"}).state
    assert recovered.pair == (other, "C")
    assert recovered.cargo == s.cargo
    assert withdraw(recovered, other).reason == "INSUFFICIENT_AGENTS"


def test_exhaustion_and_delivery_priority() -> None:
    s = start(1)
    fail = step(world(), s, PAIRED)
    assert fail.exhausted == ("A", "B")
    assert fail.state.cargo == Position(2, 1) and fail.state.pair is None
    assert fail.state.reason == "INSUFFICIENT_AGENTS"
    win = step(world(exit_x=2), replace(s, tick=199), PAIRED)
    assert win.state.reason == "DELIVERED" and win.exhausted == ("A", "B")
    with pytest.raises(ValueError):
        step(world(), win.state, {})
    assert step(world(), replace(start(), tick=199), {}).state.reason == "TIMEOUT"


def test_supply_consumed_once_before_energy_cost() -> None:
    s = replace(start(1), supplies=(Position(1, 1),))
    result = step(world(), s, {"A": "COLLECT"})
    assert result.exhausted == ("B",)
    assert not result.state.supplies and result.state.agents[0].energy == 20
    assert result.state.pair is None and result.state.reason is None
    assert step(world(), result.state, {"A": "COLLECT"}).state.agents[0].energy == 19
