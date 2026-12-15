"""F02 월드 생성·점수 인수 테스트 (T-F02-06, T-F02-07)."""

import dataclasses
import shutil
from pathlib import Path

import pytest

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Position,
    ResourceType,
    TileType,
    WorldSpec,
)
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.scenarios.config import ScenarioConfig, ScoreWeights, load_scenario_config
from mas_sandbox.scenarios.maps import MapError, ParsedMap, distances_from, parse_map
from mas_sandbox.scenarios.resource_race import agent_id_for, generate_world, score

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"


@pytest.fixture(scope="module")
def config() -> ScenarioConfig:
    return load_scenario_config(CONFIG)


@pytest.fixture(scope="module")
def parsed(config: ScenarioConfig) -> ParsedMap:
    return config.parsed_map


def exits_of(spec: WorldSpec) -> list[Position]:
    return [
        Position(x, y)
        for y, row in enumerate(spec.grid.tiles)
        for x, tile in enumerate(row)
        if tile is TileType.EXIT
    ]


# T-F02-06 ---------------------------------------------------------------------


def test_same_seed_same_world(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """T-F02-06: 같은 시드 → 같은 spec과 같은 `state_checksum`. 다른 시드면 다르다."""
    spec_a, state_a = generate_world(config, 1000)
    spec_b, state_b = generate_world(config, 1000)
    spec_c, state_c = generate_world(config, 1001)

    assert spec_a == spec_b
    assert state_checksum(static_hash(spec_a), state_a) == state_checksum(
        static_hash(spec_b), state_b
    )
    assert state_checksum(static_hash(spec_a), state_a) != state_checksum(
        static_hash(spec_c), state_c
    )


def test_exit_varies_by_seed(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """T-F02-06: 시드 1000~1029에서 고른 탈출구 위치가 2종류 이상. 매번 후보 중 정확히 1개."""
    chosen = set()
    for seed in range(1000, 1030):
        spec, _ = generate_world(config, seed)
        exits = exits_of(spec)
        assert len(exits) == 1
        assert exits[0] in parsed.exit_candidates
        chosen.add(exits[0])

    assert len(chosen) >= 2


def test_resource_counts_and_placement(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """T-F02-06: SUPPLY 8칸·LOOT 12칸·수량 1.

    자원은 벽·시작점·탈출구 후보에 없고 모든 시작점에서 도달할 수 있다.
    """
    reach = [distances_from(parsed.grid, start) for start in parsed.starts]
    forbidden = set(parsed.starts) | set(parsed.exit_candidates)
    for seed in range(1000, 1030):
        spec, state = generate_world(config, seed)
        kinds = [r.type for r in state.resources.values()]

        assert kinds.count(ResourceType.SUPPLY) == 8
        assert kinds.count(ResourceType.LOOT) == 12
        assert {r.amount for r in state.resources.values()} == {1}
        for p in state.resources:
            assert spec.grid.tile_at(p) is TileType.EMPTY
            assert p not in forbidden
            assert all(p in distances for distances in reach)


def test_agents_start_at_seats(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """T-F02-06: Agent는 좌석 시작점에 에너지 100·인벤토리 0·ACTIVE, tick 0."""
    spec, state = generate_world(config, 42)

    assert state.tick == 0
    assert spec.agent_ids == ("agent_01", "agent_02", "agent_03")
    assert state.agents == (
        AgentState("agent_01", Position(2, 2), 100, 0, AgentStatus.ACTIVE),
        AgentState("agent_02", Position(17, 2), 100, 0, AgentStatus.ACTIVE),
        AgentState("agent_03", Position(2, 17), 100, 0, AgentStatus.ACTIVE),
    )
    assert spec.rules == config.rules
    assert spec.collision_seed == derive_seed(42, "collision")


def test_world_golden_value(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """생성 순서·후보 정렬·시드 파생(DD-12·15·17)을 고정한다.

    이 값이 바뀌면 같은 시드의 이전 기록과 초기 상태가 달라진다는 뜻이다.
    """
    spec, state = generate_world(config, 42)

    assert exits_of(spec) == [Position(0, 10)]
    assert static_hash(spec) == "b4e5898064e69311caf5765d8b6b5717bf3001e1be5b237a6664a4228c5002bc"
    assert (
        state_checksum(static_hash(spec), state)
        == "6945efaca3a7d2956260252bbd24f7292da2865b24137cae9a4fc2d18f27c833"
    )


# 월드 생성 계약 -------------------------------------------------------------------


def test_resources_do_not_depend_on_agent_count(config: ScenarioConfig, parsed: ParsedMap) -> None:
    """자원 후보에서 모든 시작 표식을 빼므로 Agent 수가 달라도 같은 시드면 자원 배치가 같다."""
    two = load_scenario_config(CONFIG, {"scenario.agents": 2})
    spec3, state3 = generate_world(config, 7)
    spec2, state2 = generate_world(two, 7)

    assert dict(state2.resources) == dict(state3.resources)
    assert exits_of(spec2) == exits_of(spec3)
    assert spec2.agent_ids == ("agent_01", "agent_02")


def test_exit_count_and_stack_overrides(parsed: ParsedMap) -> None:
    custom = load_scenario_config(
        CONFIG,
        {"exits.count": 4, "resources.supply_stack": 3, "resources.loot_cells": 0},
    )
    spec, state = generate_world(custom, 5)

    assert exits_of(spec) == sorted(parsed.exit_candidates, key=lambda p: (p.y, p.x))
    assert [r.type for r in state.resources.values()] == [ResourceType.SUPPLY] * 8
    assert {r.amount for r in state.resources.values()} == {3}


def test_map_that_cannot_hold_config(config: ScenarioConfig) -> None:
    """설정을 직접 바꿔 맵이 감당하지 못하게 만들면 생성 전에 `MapError`."""
    tiny = dataclasses.replace(config, parsed_map=parse_map("1.E\n...\n"))

    with pytest.raises(MapError, match="시작 표식 2, 3"):
        generate_world(tiny, 1)


def test_world_uses_map_read_at_load(tmp_path: Path) -> None:
    """월드 생성은 맵 파일을 다시 읽지 않는다. 로드 뒤 파일이 바뀌어도 같은 격자를 쓴다."""
    shutil.copy(CONFIG, tmp_path / "scenario.toml")
    (tmp_path / "maps").mkdir()
    map_file = tmp_path / "maps" / "resource_race_01.txt"
    shutil.copy(ROOT / "configs" / "maps" / "resource_race_01.txt", map_file)
    config = load_scenario_config(tmp_path / "scenario.toml")
    before = generate_world(config, 42)

    map_file.write_text(map_file.read_text().replace("....", "####", 1), encoding="utf-8")

    assert generate_world(config, 42) == before
    assert load_scenario_config(tmp_path / "scenario.toml").map_sha256 != config.map_sha256


@pytest.mark.parametrize("seed", [-1, 2**63])
def test_seed_out_of_range(config: ScenarioConfig, parsed: ParsedMap, seed: int) -> None:
    with pytest.raises(ValueError, match="2\\^63"):
        generate_world(config, seed)


def test_agent_id_for() -> None:
    assert [agent_id_for(s) for s in (1, 2, 9)] == ["agent_01", "agent_02", "agent_09"]


# T-F02-07 ---------------------------------------------------------------------


def agent(status: AgentStatus, inventory: int) -> AgentState:
    return AgentState("agent_01", Position(0, 0), 10, inventory, status)


@pytest.mark.parametrize(
    ("status", "inventory", "expected"),
    [
        (AgentStatus.EXTRACTED, 3, 50),
        (AgentStatus.EXHAUSTED, 5, 0),
        (AgentStatus.EXTRACTED, 0, 20),
        (AgentStatus.TIMED_OUT, 2, 0),
        (AgentStatus.ACTIVE, 4, 0),
    ],
)
def test_score(status: AgentStatus, inventory: int, expected: int) -> None:
    """T-F02-07: 탈출 + LOOT 3 → 50, 소진 + 5 → 0, 탈출 + 0 → 20, 시간 초과 + 2 → 0 (ACTIVE도 0)."""
    assert score(agent(status, inventory), ScoreWeights()) == expected


def test_score_uses_weights() -> None:
    assert score(agent(AgentStatus.EXTRACTED, 2), ScoreWeights(loot=7, extraction=1)) == 15
