from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.models import GridMap, Position, TileType
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import formation_reachable, generate_world, parse_world

FIXTURE = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


def test_fixed_world() -> None:
    spec, state = parse_world(FIXTURE.read_text())
    assert state.cargo == Position(2, 2)
    assert len(state.agents) == 3
    assert spec.grid.tile_at(Position(5, 2)) == TileType.EXIT


@pytest.mark.parametrize("terrain", ["default", "open", "bottleneck", "rooms"])
def test_generated_layouts_are_repeatable(terrain: str) -> None:
    config = CooperationConfig()
    for seed in range(3):
        first = generate_world(config, seed, terrain)
        assert first == generate_world(config, seed, terrain)
        assert len(first[1].supplies) == config.supply_cells
    assert generate_world(config, 0, terrain)[1] != generate_world(config, 1, terrain)[1]


def test_single_cell_path_is_not_enough() -> None:
    # One-cell L corridor lets a point turn, but neither carrier can pass the other.
    grid = GridMap(
        3,
        3,
        (
            (TileType.EMPTY, TileType.WALL, TileType.WALL),
            (TileType.EMPTY, TileType.WALL, TileType.WALL),
            (TileType.EMPTY, TileType.EMPTY, TileType.EXIT),
        ),
    )
    assert not formation_reachable(grid, Position(0, 0), Position(2, 2))


def test_open_room_allows_reorientation() -> None:
    grid = GridMap(4, 4, tuple((TileType.EMPTY,) * 4 for _ in range(4)))
    assert formation_reachable(grid, Position(0, 0), Position(3, 3))


@pytest.mark.parametrize("text", ["", "ABC$E\n..", "ABC$?", "ABC$EE"])
def test_bad_maps(text: str) -> None:
    with pytest.raises(ValueError):
        parse_world(text)


def test_small_configuration_rejected() -> None:
    with pytest.raises(ValueError, match="MAP_TOO_SMALL"):
        generate_world(replace(CooperationConfig(), width=5), 42)


def test_isolated_start_rejected() -> None:
    with pytest.raises(ValueError, match="START_UNREACHABLE"):
        parse_world("A.$.E#C\n.B...##")


def test_insufficient_space_in_bordered_map() -> None:
    with pytest.raises(ValueError, match="INSUFFICIENT_CELLS"):
        generate_world(CooperationConfig(width=6, height=6, supply_cells=12), 42, "open")


def test_rooms_have_no_isolated_quadrant() -> None:
    rejected: list[str] = []
    for seed in range(15):
        generate_world(CooperationConfig(), seed, "rooms", rejected_reasons=rejected)
    assert rejected == []
