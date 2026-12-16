"""ADV-02 맵의 비교 조건, 접근 가능성과 실제 CLI 로딩을 검증한다."""

import subprocess
import sys
from pathlib import Path

import pytest

from mas_sandbox.core.models import Position, TileType
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.maps import distances_from
from mas_sandbox.scenarios.resource_race import generate_world

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", ["open", "maze", "bottleneck", "rooms"])
def test_advanced_map_contract(name: str) -> None:
    baseline = load_scenario_config(ROOT / "configs/resource_race.toml")
    config = load_scenario_config(ROOT / f"configs/resource_race_{name}.toml")
    parsed = config.parsed_map
    assert (parsed.grid.width, parsed.grid.height) == (20, 20)
    assert parsed.starts == baseline.parsed_map.starts
    assert parsed.exit_candidates == baseline.parsed_map.exit_candidates
    expected = baseline.to_dict()
    expected["scenario"]["map"] = config.map_ref
    assert config.to_dict() == expected
    for start in parsed.starts:
        distances = distances_from(parsed.grid, start)
        assert all(exit_position in distances for exit_position in parsed.exit_candidates)
        assert all(
            position in distances
            for position in (Position(x, y) for y in range(20) for x in range(20))
            if parsed.grid.tile_at(position) is not TileType.WALL
        )
    for seed in (1000, 1001, 1029):
        assert generate_world(config, seed) == generate_world(config, seed)


@pytest.mark.parametrize("name", ["open", "maze", "bottleneck", "rooms"])
def test_cli_loads_advanced_map(name: str, tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mas_sandbox",
            "run",
            "--scenario",
            f"resource_race_{name}",
            "--seed",
            "1000",
            "--policies",
            "greedy,greedy,greedy",
            "--max-ticks",
            "3",
            "--out",
            str(tmp_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
