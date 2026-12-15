"""resource_race 시나리오: 초기 월드 생성과 점수(F02, PLAN §6.1·§6.2).

생성 순서와 시드(DD-12): 탈출구 선택(DD-17) → 자원 배치(DD-15) → 좌석순 Agent 배치(DD-16) →
`collision_seed`. 용도마다 루트 시드에서 따로 파생한 난수를 쓰므로, 한 단계의 후보 수가
바뀌어도 다른 단계의 결과는 그대로다.

이 순서와 후보 정렬은 기록 재현의 일부다. 바꾸면 같은 시드의 이전 기록과 초기 상태가 달라진다.
"""

from __future__ import annotations

from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    GridMap,
    Position,
    Resource,
    ResourceType,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.scenarios.config import ScenarioConfig, ScoreWeights
from mas_sandbox.scenarios.maps import resource_candidates, validate_map


def agent_id_for(seat: int) -> str:
    """좌석 번호의 Agent ID(DD-16). 좌석 1 → `agent_01`."""
    return f"agent_{seat:02d}"


def _with_exits(grid: GridMap, exits: list[Position]) -> GridMap:
    rows = [list(row) for row in grid.tiles]
    for p in exits:
        rows[p.y][p.x] = TileType.EXIT
    return GridMap(width=grid.width, height=grid.height, tiles=tuple(tuple(r) for r in rows))


def generate_world(config: ScenarioConfig, root_seed: int) -> tuple[WorldSpec, WorldState]:
    """같은 `(config, root_seed)`면 항상 같은 `WorldSpec`과 tick 0 `WorldState`를 만든다.

    맵은 `config.parsed_map`(설정을 로드할 때 읽은 것)을 쓰고 파일을 다시 읽지 않는다.

    - 탈출구: `(y, x)` 순 후보를 탈출구 시드로 섞어 앞에서 `exit_count`개. 고른 칸만 EXIT다.
    - 자원: `resource_candidates()`를 자원 시드로 섞어 SUPPLY `supply_cells`칸, 다음
      LOOT `loot_cells`칸. 고르지 않은 탈출구 후보에도 자원을 놓지 않는다.
    - Agent: 좌석 `1..agents`의 시작점에 `agent_0i`, 에너지 `initial_energy`, 인벤토리 0, ACTIVE.

    맵이 설정을 감당하지 못하면 `MapError`, 시드가 범위 밖이면 `ValueError`·`TypeError`다.
    """
    parsed = config.parsed_map
    resource_cells = config.supply_cells + config.loot_cells
    # load_scenario_config()가 이미 확인했지만, 설정을 직접 만든 경우를 위해 다시 본다.
    validate_map(parsed, config.agents, config.exit_count, resource_cells)

    exit_rng = DeterministicRng(derive_seed(root_seed, "world", "exit"))
    exits = exit_rng.shuffle(parsed.exit_candidates)[: config.exit_count]

    resource_rng = DeterministicRng(derive_seed(root_seed, "world", "resources"))
    cells = resource_rng.shuffle(resource_candidates(parsed))[:resource_cells]
    supply = Resource(ResourceType.SUPPLY, config.supply_stack)
    loot = Resource(ResourceType.LOOT, config.loot_stack)
    resources = {p: supply if i < config.supply_cells else loot for i, p in enumerate(cells)}

    seats = range(1, config.agents + 1)
    agents = [
        AgentState(
            agent_id=agent_id_for(seat),
            position=parsed.start_of(seat),
            energy=config.rules.initial_energy,
            inventory=0,
            status=AgentStatus.ACTIVE,
        )
        for seat in seats
    ]

    spec = WorldSpec(
        grid=_with_exits(parsed.grid, exits),
        rules=config.rules,
        agent_ids=tuple(agent_id_for(seat) for seat in seats),
        collision_seed=derive_seed(root_seed, "collision"),
    )
    return spec, WorldState.create(tick=0, agents=agents, resources=resources)


def score(agent: AgentState, weights: ScoreWeights) -> int:
    """PLAN §6.2: `loot × 확정 수집품 + extraction × 탈출 성공`.

    탈출(EXTRACTED)한 Agent만 점수를 얻는다. 소진·시간 초과·아직 ACTIVE면 인벤토리와 무관하게 0.
    """
    if agent.status is not AgentStatus.EXTRACTED:
        return 0
    return weights.loot * agent.inventory + weights.extraction
