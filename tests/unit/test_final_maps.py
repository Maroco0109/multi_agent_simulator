"""Final evaluation layouts are connected and preserve the common scenario contract."""

from pathlib import Path

import pytest

from mas_sandbox.core.models import TileType
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.maps import distances_from, read_map, validate_map
from mas_sandbox.scenarios.resource_race import generate_world

ROOT = Path(__file__).resolve().parents[2] / "configs"


@pytest.mark.parametrize("name", ["loop", "fork"])
def test_final_map_connectivity_and_rules(name):
    config = load_scenario_config(ROOT / f"resource_race_{name}.toml")
    reference = load_scenario_config(ROOT / "resource_race_rooms.toml")
    parsed = read_map(ROOT / "maps" / f"resource_race_{name}.txt")
    assert (parsed.grid.width, parsed.grid.height) == (20, 20)
    validate_map(parsed, agents=3, exit_count=1, resources=20)
    floor_count = sum(tile is not TileType.WALL for row in parsed.grid.tiles for tile in row)
    assert 340 <= floor_count <= 380
    for start in parsed.starts:
        distances = distances_from(parsed.grid, start)
        assert len(distances) == floor_count
        assert all(8 <= distances[p] <= 30 for p in parsed.exit_candidates)
    actual = config.to_dict()
    expected = reference.to_dict()
    actual["scenario"]["map"] = expected["scenario"]["map"]
    assert actual == expected
    for seed in (40, 41, 42):
        first = generate_world(config, seed)
        assert first == generate_world(config, seed)


def test_final_layouts_are_distinct_from_development_maps():
    existing = [
        path.read_bytes()
        for path in (ROOT / "maps").glob("*.txt")
        if path.stem not in ("resource_race_loop", "resource_race_fork")
    ]
    loop = (ROOT / "maps/resource_race_loop.txt").read_bytes()
    fork = (ROOT / "maps/resource_race_fork.txt").read_bytes()
    assert loop != fork
    assert loop not in existing and fork not in existing
