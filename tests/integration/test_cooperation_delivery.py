"""CO-02 무통신 고정 행동열로 엔진과 맵을 함께 검증한다."""

from pathlib import Path

from mas_sandbox.core.models import Direction, Position
from mas_sandbox.core.transport import Command, step
from mas_sandbox.scenarios.cooperation_maps import parse_world


def test_delivery_without_messages() -> None:
    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    spec, state = parse_world(path.read_text())
    east = Direction.E
    actions: list[dict[str, Command]] = [
        {"A": east},
        {"A": "LINK", "B": "LINK"},
        {"A": east, "B": east},
        {"A": east, "B": east},
        {"A": east, "B": east},
    ]
    for tick, commands in enumerate(actions, 1):
        result = step(spec, state, commands)
        assert not result.blocked and not result.disagreed
        state = result.state
        assert state.tick == tick
        assert state.cargo == Position(max(2, tick), 2)
        if tick >= 2:
            assert state.pair == ("A", "B")
            assert state.agents[1].position == state.cargo.moved(Direction.S)
    assert state.reason == "DELIVERED"


def test_generated_transport_invariants() -> None:
    """고정 난수 행동으로 충돌·이탈 후 점유와 화물 보존을 검사한다."""
    from mas_sandbox.core.models import TileType
    from mas_sandbox.core.rng import DeterministicRng
    from mas_sandbox.core.transport import withdraw
    from mas_sandbox.scenarios.cooperation import CooperationConfig
    from mas_sandbox.scenarios.cooperation_maps import generate_world

    choices: list[Command] = [*Direction, "WAIT", "COLLECT", "LINK", "RELEASE"]
    rng = DeterministicRng(42)
    for terrain in ("default", "open", "bottleneck", "rooms"):
        for seed in range(15):
            spec, state = generate_world(CooperationConfig(), seed, terrain)
            while not state.reason:
                if state.tick == 39:
                    state = withdraw(state, "ABC"[seed % 3])
                commands = {a.agent_id: choices[rng.randbelow(len(choices))] for a in state.agents}
                before = state
                state = step(spec, state, commands).state
                positions = {a.agent_id: a.position for a in state.agents}
                assert len(set(positions.values())) == len(state.agents)
                assert all(
                    spec.grid.tile_at(p) != TileType.WALL
                    for p in [state.cargo, *positions.values()]
                )
                if not before.pair:
                    assert state.cargo == before.cargo
                if state.pair:
                    lead, support = state.pair
                    assert positions[lead] == state.cargo
                    assert positions[support] in [state.cargo.moved(d) for d in Direction]
