"""F05 인수 테스트 T-F05-12: 무작위 행동 에피소드에서 매 Tick 불변식이 지켜진다(PLAN §14.2).

두 종류의 월드를 시드 50개씩 돌린다.
- 초안 맵(F02 `generate_world`): 실제 실험과 같은 맵·규칙. 홀수 시드는 `max_ticks = 60`으로 줄여
  `MAX_TICKS` 종료와 TIMED_OUT도 나오게 한다.
- 작은 무작위 월드(3~8 × 3~8): 탈출구가 가깝고 스택이 1~3이라 탈출·스택 감소·충돌이 자주 난다.

행동은 Tick마다 ACTIVE Agent별로 `DeterministicRng`가 후보 7개 중 하나를 고른다. 불변식은 엔진
코드를 쓰지 않고 이전 상태와 결과만 보고 따로 계산한다.
"""

from collections import Counter
from pathlib import Path

from mas_sandbox.core.actions import CANDIDATE_ACTIONS, Action, ActionType, Outcome
from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.engine import TickResult, step
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    GridMap,
    Position,
    Resource,
    ResourceType,
    Rules,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "resource_race.toml"
ACTIVE = AgentStatus.ACTIVE
INACTIVE_STATUSES = (AgentStatus.EXTRACTED, AgentStatus.EXHAUSTED, AgentStatus.TIMED_OUT)


class Coverage:
    """불변식 검사가 빈 통과가 아니도록, 확인하려는 상황이 실제로 몇 번 나왔는지 센다."""

    def __init__(self) -> None:
        self.outcomes = Counter[Outcome]()
        self.final_statuses = Counter[AgentStatus]()
        # 이 Tick에 ACTIVE에서 비활성으로 바뀐 횟수. 처음부터 비활성인 Agent는 세지 않는다.
        self.transitions = Counter[AgentStatus]()
        self.reasons = Counter[str]()
        self.removed = 0
        self.decreased = 0
        self.ticks = 0


def check_tick(
    spec: WorldSpec, spec_hash: str, before: WorldState, result: TickResult, cov: Coverage
) -> None:
    """Tick 하나의 불변식. `before`는 Tick 시작 상태, `result`는 그 Tick의 결과."""
    rules, grid, after = spec.rules, spec.grid, result.state
    t = before.tick + 1

    # tick은 1씩 증가하고 max_ticks를 넘지 않는다.
    assert result.tick == after.tick == t <= rules.max_ticks

    # ACTIVE Agent들은 서로 다른 통과 가능한 칸에 있다.
    active_cells = [a.position for a in after.agents if a.status is ACTIVE]
    assert len(active_cells) == len(set(active_cells))
    for p in active_cells:
        assert grid.in_bounds(p) and grid.tile_at(p) is not TileType.WALL

    # 0 ≤ energy ≤ max_energy, 인벤토리는 줄지 않는다.
    for a in after.agents:
        assert 0 <= a.energy <= rules.max_energy
        assert a.inventory >= before.agent(a.agent_id).inventory

    # 기록은 Tick을 ACTIVE로 시작한 Agent만, id 순으로. 전후 값이 상태와 맞는다.
    assert tuple(r.agent_id for r in result.records) == before.active_ids()
    loot_collects = 0
    for r in result.records:
        prev, cur = before.agent(r.agent_id), after.agent(r.agent_id)
        assert (r.position_before, r.energy_before, r.inventory_before) == (
            prev.position,
            prev.energy,
            prev.inventory,
        )
        assert (r.position_after, r.energy_after, r.inventory_after, r.status_after) == (
            cur.position,
            cur.energy,
            cur.inventory,
            cur.status,
        )
        cov.outcomes[r.outcome] += 1
        # 실패한 행동은 WAIT으로 적용되고, 성공하면 제출한 행동 그대로다.
        assert r.applied == (r.submitted if r.outcome is Outcome.SUCCESS else Action.wait())
        # 한 칸 이하로 움직이고, 움직였다면 MOVE가 성공한 것이다.
        dist = abs(cur.position.x - prev.position.x) + abs(cur.position.y - prev.position.y)
        assert dist == (1 if r.applied.type is ActionType.MOVE else 0)
        # 상태 전환(DD-03).
        if cur.status is not ACTIVE:
            cov.transitions[cur.status] += 1
        # 적용된 EXTRACT(= 성공)와 EXTRACTED 전환은 서로를 함의한다.
        assert (cur.status is AgentStatus.EXTRACTED) == (r.applied.type is ActionType.EXTRACT)
        if cur.status is AgentStatus.EXTRACTED:
            assert grid.tile_at(prev.position) is TileType.EXIT
            assert cur.energy == prev.energy
        elif r.collected is ResourceType.SUPPLY:
            gained = min(prev.energy + rules.supply_gain, rules.max_energy)
            assert cur.energy == max(gained - rules.energy_per_tick, 0)
        else:
            assert cur.energy == max(prev.energy - rules.energy_per_tick, 0)
        if cur.status is AgentStatus.EXHAUSTED:
            assert cur.energy == 0
        if cur.status is AgentStatus.TIMED_OUT:
            assert t == rules.max_ticks and cur.energy > 0
        if cur.status is ACTIVE:
            assert cur.energy > 0 and t < rules.max_ticks
        if r.collected is not None:
            assert r.applied.type is ActionType.COLLECT
            assert before.resources[prev.position].type is r.collected
        loot_collects += r.collected is ResourceType.LOOT
        assert cur.inventory - prev.inventory == (r.collected is ResourceType.LOOT)

    # 비활성 Agent는 바뀌지 않는다(행동하지 않고 마지막 위치·인벤토리를 남긴다).
    for prev in before.agents:
        if prev.status is not ACTIVE:
            assert after.agent(prev.agent_id) == prev

    # 남아 있는 자원 수량 ≥ 1, 수집한 만큼만 줄어든다.
    assert all(res.amount >= 1 for res in after.resources.values())
    assert set(after.resources) <= set(before.resources)
    collects = sum(r.collected is not None for r in result.records)
    total_before = sum(res.amount for res in before.resources.values())
    total_after = sum(res.amount for res in after.resources.values())
    assert total_before - total_after == collects == len(result.resource_changes)
    for change in result.resource_changes:
        assert before.resources[change.position] == Resource(change.type, change.amount_before)
        assert change.amount_after == change.amount_before - 1
        if change.amount_after == 0:
            assert change.position not in after.resources
            cov.removed += 1
        else:
            assert after.resources[change.position] == Resource(change.type, change.amount_after)
            cov.decreased += 1
    assert loot_collects == sum(c.type is ResourceType.LOOT for c in result.resource_changes)

    # 체크섬은 결과 상태의 체크섬이다(DD-13).
    assert result.checksum == state_checksum(spec_hash, after)

    # 종료: max_ticks에 닿았거나 ACTIVE가 없을 때만, 이유는 MAX_TICKS 우선.
    no_active = not any(a.status is ACTIVE for a in after.agents)
    assert result.terminated == (t == rules.max_ticks or no_active)
    if t == rules.max_ticks:
        assert result.termination_reason == "MAX_TICKS"
    elif no_active:
        assert result.termination_reason == "ALL_INACTIVE"
    else:
        assert result.termination_reason is None
    cov.ticks += 1


def run_random_episode(spec: WorldSpec, state: WorldState, seed: int, cov: Coverage) -> None:
    rng = DeterministicRng(derive_seed(seed, "test", "actions"))
    spec_hash = static_hash(spec)
    while True:
        actions = {agent_id: rng.choice(CANDIDATE_ACTIONS) for agent_id in state.active_ids()}
        result = step(spec, state, actions)
        check_tick(spec, spec_hash, state, result, cov)
        state = result.state
        if result.terminated:
            break
    assert state.tick <= spec.rules.max_ticks
    assert result.termination_reason is not None
    cov.reasons[result.termination_reason] += 1
    cov.final_statuses.update(a.status for a in state.agents)
    assert ACTIVE not in {a.status for a in state.agents}


def small_world(seed: int) -> tuple[WorldSpec, WorldState]:
    """작은 무작위 월드. ACTIVE Agent는 서로 다른 통과 가능한 칸, 비활성 Agent는 아무 칸."""
    rng = DeterministicRng(derive_seed(seed, "test", "world"))
    while True:
        width, height = 3 + rng.randbelow(6), 3 + rng.randbelow(6)
        rows = ["".join(rng.choice("##X.......") for _ in range(width)) for _ in range(height)]
        open_cells = [
            Position(x, y) for y in range(height) for x in range(width) if rows[y][x] != "#"
        ]
        if len(open_cells) >= 3 and any("X" in row for row in rows):
            break
    tile_of = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}
    grid = GridMap(width, height, tuple(tuple(tile_of[c] for c in row) for row in rows))
    rules = Rules(
        max_ticks=5 + rng.randbelow(36),
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1 + rng.randbelow(3),
        supply_gain=20,
        vision_radius=3,
    )
    n_agents = 2 + rng.randbelow(min(6, len(open_cells)) - 1)
    cells = rng.shuffle(open_cells)
    agents = []
    for i, cell in enumerate(cells[:n_agents]):
        status = ACTIVE if rng.randbelow(5) else rng.choice(INACTIVE_STATUSES)
        energy = 1 + rng.randbelow(100)
        agents.append(AgentState(f"agent_{i:02d}", cell, energy, rng.randbelow(3), status))
    if not any(a.status is ACTIVE for a in agents):
        agents[0] = AgentState(agents[0].agent_id, agents[0].position, 50, 0, ACTIVE)
    resources = {
        cell: Resource(rng.choice((ResourceType.SUPPLY, ResourceType.LOOT)), 1 + rng.randbelow(3))
        for cell in open_cells
        if rng.randbelow(2) == 0
    }
    spec = WorldSpec(grid, rules, tuple(a.agent_id for a in agents), derive_seed(seed, "c"))
    return spec, WorldState.create(0, agents, resources)


def test_invariants_on_draft_map() -> None:
    """T-F05-12: 초안 맵, 시드 50개."""
    cov = Coverage()
    for seed in range(50):
        overrides = {"scenario.max_ticks": 60} if seed % 2 else None
        config = load_scenario_config(CONFIG, overrides)
        spec, state = generate_world(config, root_seed=seed)
        run_random_episode(spec, state, seed, cov)

    assert cov.ticks > 4000
    assert cov.reasons["MAX_TICKS"] == 25 and cov.reasons["ALL_INACTIVE"] > 0
    assert cov.transitions[AgentStatus.TIMED_OUT] > 0
    assert cov.transitions[AgentStatus.EXHAUSTED] > 0
    assert cov.removed > 0
    # 초안 맵은 시작점이 서로 멀어 점유·충돌이 드물고, 시작 칸에 자원이 없어 SUPPLY_FULL(Tick 1에만
    # 가능, DD-05)은 나오지 않는다. 그 셋은 작은 무작위 월드 쪽에서 센다.
    common = {
        Outcome.SUCCESS,
        Outcome.OUT_OF_BOUNDS,
        Outcome.BLOCKED_WALL,
        Outcome.NO_RESOURCE,
        Outcome.NOT_ON_EXIT,
    }
    assert common <= set(cov.outcomes)


def test_invariants_on_small_random_worlds() -> None:
    """T-F05-12: 작은 무작위 월드, 시드 50개. 비활성 상태 3가지와 종료 이유 2가지가 모두 나온다.

    SUPPLY_FULL은 에너지가 `max_energy`인 Tick 1에만 날 수 있어(DD-05) 무작위 행동으로는 거의
    나오지 않는다. 엔진에서는 다른 정적 실패와 같은 경로(applied = WAIT)이고, 단위 테스트
    `test_failed_collect_changes_nothing`과 F03 테스트가 따로 확인한다.
    """
    cov = Coverage()
    for seed in range(50):
        spec, state = small_world(seed)
        run_random_episode(spec, state, seed, cov)

    assert set(Outcome) - set(cov.outcomes) <= {Outcome.SUPPLY_FULL}
    assert cov.outcomes[Outcome.BLOCKED_OCCUPIED] >= 50
    assert cov.outcomes[Outcome.COLLISION_LOST] >= 5
    for status in INACTIVE_STATUSES:
        assert cov.transitions[status] >= 20
    assert cov.reasons["MAX_TICKS"] > 0 and cov.reasons["ALL_INACTIVE"] > 0
    assert cov.removed > 0 and cov.decreased > 0
