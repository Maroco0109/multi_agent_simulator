"""F05 Tick 엔진 인수 테스트 (T-F05-01 ~ T-F05-10, T-F05-13).

T-F05-11(프로세스 간 결정론)은 `tests/integration/test_engine_determinism.py`, T-F05-12(불변식)는
`tests/integration/test_engine_invariants.py`에 있다.
"""

import copy
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from mas_sandbox.core.actions import CANDIDATE_ACTIONS, Action, Outcome
from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.engine import (
    AgentTickRecord,
    ResourceChange,
    TickResult,
    collision_priority,
    step,
)
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Direction,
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
from mas_sandbox.scenarios.config import ScoreWeights, load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world, score

N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
WAIT, COLLECT, EXTRACT = Action.wait(), Action.collect(), Action.extract()
ACTIVE, EXTRACTED = AgentStatus.ACTIVE, AgentStatus.EXTRACTED
EXHAUSTED, TIMED_OUT = AgentStatus.EXHAUSTED, AgentStatus.TIMED_OUT
SUPPLY, LOOT = ResourceType.SUPPLY, ResourceType.LOOT
TILES = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}
CONFIG = Path(__file__).resolve().parents[2] / "configs" / "resource_race.toml"

# 5×5 테스트 맵. 벽 (1,1)·(3,3), 탈출구 (4,0).
MAP_5X5 = (
    "....X",
    ".#...",
    ".....",
    "...#.",
    ".....",
)
EXIT_CELL = Position(4, 0)


def make_rules(
    *,
    max_ticks: int = 200,
    initial_energy: int = 100,
    energy_per_tick: int = 1,
) -> Rules:
    return Rules(
        max_ticks=max_ticks,
        initial_energy=initial_energy,
        max_energy=100,
        energy_per_tick=energy_per_tick,
        supply_gain=20,
        vision_radius=3,
    )


def make_spec(agent_ids: Iterable[str], rules: Rules | None = None, seed: int = 0) -> WorldSpec:
    tiles = tuple(tuple(TILES[c] for c in row) for row in MAP_5X5)
    grid = GridMap(len(MAP_5X5[0]), len(MAP_5X5), tiles)
    return WorldSpec(grid, rules or make_rules(), tuple(agent_ids), collision_seed=seed)


def agent(
    agent_id: str,
    x: int,
    y: int,
    *,
    energy: int = 50,
    inventory: int = 0,
    status: AgentStatus = ACTIVE,
) -> AgentState:
    return AgentState(agent_id, Position(x, y), energy, inventory, status)


def world(
    agents: Sequence[AgentState],
    resources: Mapping[Position, Resource] | None = None,
    *,
    tick: int = 0,
    rules: Rules | None = None,
    seed: int = 0,
) -> tuple[WorldSpec, WorldState]:
    spec = make_spec((a.agent_id for a in agents), rules, seed)
    return spec, WorldState.create(tick, agents, resources or {})


def record_of(result: TickResult, agent_id: str) -> AgentTickRecord:
    (record,) = [r for r in result.records if r.agent_id == agent_id]
    return record


# T-F05-01 기본 소모 ---------------------------------------------------------------


def test_wait_consumes_energy() -> None:
    """T-F05-01: WAIT은 위치를 지키고 에너지 1을 쓴다. 100 → 99."""
    spec, state = world([agent("a", 2, 2, energy=100)])

    result = step(spec, state, {"a": WAIT})

    assert result.records == (
        AgentTickRecord(
            agent_id="a",
            submitted=WAIT,
            applied=WAIT,
            outcome=Outcome.SUCCESS,
            position_before=Position(2, 2),
            position_after=Position(2, 2),
            energy_before=100,
            energy_after=99,
            inventory_before=0,
            inventory_after=0,
            status_after=ACTIVE,
            collected=None,
        ),
    )
    assert result.state.agent("a") == agent("a", 2, 2, energy=99)
    assert result.tick == result.state.tick == 1
    assert result.resource_changes == ()


def test_failed_move_into_wall_still_consumes_energy() -> None:
    """T-F05-01: 벽으로 MOVE(`BLOCKED_WALL`)해도 50 → 49, 위치 그대로, applied는 WAIT."""
    spec, state = world([agent("a", 1, 2, energy=50)])

    record = record_of(step(spec, state, {"a": Action.move(N)}), "a")

    assert record.outcome is Outcome.BLOCKED_WALL
    assert (record.submitted, record.applied) == (Action.move(N), WAIT)
    assert record.position_after == record.position_before == Position(1, 2)
    assert (record.energy_before, record.energy_after) == (50, 49)


def test_successful_move_changes_position() -> None:
    spec, state = world([agent("a", 2, 2, energy=50)])

    result = step(spec, state, {"a": Action.move(E)})

    record = record_of(result, "a")
    assert (record.outcome, record.applied) == (Outcome.SUCCESS, Action.move(E))
    assert record.position_after == Position(3, 2)
    assert result.state.agent("a") == agent("a", 3, 2, energy=49)


def test_collision_loser_waits_and_consumes_energy() -> None:
    """같은 빈 칸 경쟁에서 진 Agent도 제자리에서 에너지를 쓴다."""
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2)])

    result = step(spec, state, {"a": Action.move(E), "b": Action.move(W)})

    winner = min(("a", "b"), key=result.priority.index)
    loser = "b" if winner == "a" else "a"
    assert record_of(result, winner).position_after == Position(2, 2)
    lost = record_of(result, loser)
    assert (lost.outcome, lost.applied) == (Outcome.COLLISION_LOST, WAIT)
    assert lost.position_after == lost.position_before
    assert lost.energy_after == 49


# T-F05-02 SUPPLY 수집 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("energy_before", "energy_after"),
    [(50, 69), (90, 99), (99, 99), (1, 20)],
)
def test_supply_collect_caps_then_consumes(energy_before: int, energy_after: int) -> None:
    """T-F05-02: 회복 후 상한(100)을 적용하고 그다음 1을 쓴다. 에너지 1에서도 ACTIVE로 남는다."""
    cell = Position(2, 2)
    spec, state = world([agent("a", 2, 2, energy=energy_before)], {cell: Resource(SUPPLY, 1)})

    result = step(spec, state, {"a": COLLECT})

    record = record_of(result, "a")
    assert record.outcome is Outcome.SUCCESS
    assert record.collected is SUPPLY
    assert record.energy_after == energy_after
    assert record.status_after is ACTIVE
    assert record.inventory_after == 0


@pytest.mark.parametrize("rtype", [SUPPLY, LOOT])
def test_last_stack_is_removed(rtype: ResourceType) -> None:
    """T-F05-02: 스택 1을 수집하면 자원이 상태에서 사라지고 `ResourceChange(1 → 0)`이 남는다."""
    cell, other = Position(2, 2), Position(0, 4)
    resources = {cell: Resource(rtype, 1), other: Resource(LOOT, 3)}
    spec, state = world([agent("a", 2, 2)], resources)

    result = step(spec, state, {"a": COLLECT})

    assert result.resource_changes == (ResourceChange(cell, rtype, 1, 0),)
    assert dict(result.state.resources) == {other: Resource(LOOT, 3)}


def test_stack_of_two_decreases_to_one() -> None:
    """T-F05-02: 스택 2면 1로 줄어든다. LOOT는 인벤토리 +1."""
    cell = Position(2, 2)
    spec, state = world([agent("a", 2, 2, inventory=3)], {cell: Resource(LOOT, 2)})

    result = step(spec, state, {"a": COLLECT})

    assert result.resource_changes == (ResourceChange(cell, LOOT, 2, 1),)
    assert dict(result.state.resources) == {cell: Resource(LOOT, 1)}
    record = record_of(result, "a")
    assert (record.inventory_before, record.inventory_after) == (3, 4)
    assert record.collected is LOOT
    assert (record.energy_before, record.energy_after) == (50, 49)


@pytest.mark.parametrize(
    ("energy", "resources", "outcome"),
    [
        (50, {}, Outcome.NO_RESOURCE),
        (100, {Position(2, 2): Resource(SUPPLY, 1)}, Outcome.SUPPLY_FULL),
    ],
)
def test_failed_collect_changes_nothing(
    energy: int, resources: dict[Position, Resource], outcome: Outcome
) -> None:
    spec, state = world([agent("a", 2, 2, energy=energy)], resources)

    result = step(spec, state, {"a": COLLECT})

    record = record_of(result, "a")
    assert (record.outcome, record.applied, record.collected) == (outcome, WAIT, None)
    assert record.energy_after == energy - 1
    assert result.resource_changes == ()
    assert dict(result.state.resources) == resources


def test_two_agents_collect_on_their_own_cells() -> None:
    """같은 Tick의 수집 두 건은 각자 칸의 스택만 줄이고 `(y, x)` 순으로 기록된다."""
    a_cell, b_cell = Position(4, 1), Position(0, 3)
    resources = {a_cell: Resource(SUPPLY, 2), b_cell: Resource(LOOT, 1)}
    # agent_id 순(a, b)과 칸 순((0,3)이 y=3, (4,1)이 y=1)을 일부러 반대로 둔다.
    spec, state = world([agent("a", 0, 3), agent("b", 4, 1)], resources)

    result = step(spec, state, {"a": COLLECT, "b": COLLECT})

    assert result.resource_changes == (
        ResourceChange(a_cell, SUPPLY, 2, 1),
        ResourceChange(b_cell, LOOT, 1, 0),
    )
    assert record_of(result, "a").collected is LOOT
    assert record_of(result, "b").collected is SUPPLY


def test_energy_never_goes_negative() -> None:
    """소모량이 남은 에너지보다 커도 0에서 멈추고 EXHAUSTED(PLAN §14.1 음수 방지)."""
    rules = make_rules(energy_per_tick=3)
    spec, state = world(
        [agent("a", 2, 2, energy=2), agent("b", 0, 4, energy=1)],
        {Position(0, 4): Resource(SUPPLY, 1)},
        rules=rules,
    )

    result = step(spec, state, {"a": WAIT, "b": COLLECT})

    assert result.state.agent("a") == agent("a", 2, 2, energy=0, status=EXHAUSTED)
    # 1 + 20 = 21, 소모 3 → 18
    assert result.state.agent("b") == agent("b", 0, 4, energy=18)


# T-F05-03 탈출 / T-F05-04 소진 ------------------------------------------------------


def test_extract_with_last_energy() -> None:
    """T-F05-03: 에너지 1로 탈출구 위 EXTRACT → EXTRACTED, 에너지 1 그대로, 인벤토리 유지."""
    spec, state = world([agent("a", 4, 0, energy=1, inventory=2), agent("b", 0, 4)])

    result = step(spec, state, {"a": EXTRACT, "b": WAIT})

    record = record_of(result, "a")
    assert (record.outcome, record.applied) == (Outcome.SUCCESS, EXTRACT)
    assert (record.energy_after, record.inventory_after) == (1, 2)
    assert record.status_after is EXTRACTED
    assert result.state.agent("a") == agent("a", 4, 0, energy=1, inventory=2, status=EXTRACTED)


def test_failed_extract_is_wait() -> None:
    spec, state = world([agent("a", 3, 0, energy=1)])

    record = record_of(step(spec, state, {"a": EXTRACT}), "a")

    assert (record.outcome, record.applied) == (Outcome.NOT_ON_EXIT, WAIT)
    assert (record.energy_after, record.status_after) == (0, EXHAUSTED)


def test_wait_with_last_energy_exhausts() -> None:
    """T-F05-04: 에너지 1에서 WAIT → EXHAUSTED, 에너지 0."""
    spec, state = world([agent("a", 2, 2, energy=1, inventory=4), agent("b", 0, 4)])

    result = step(spec, state, {"a": WAIT, "b": WAIT})

    assert result.state.agent("a") == agent("a", 2, 2, energy=0, inventory=4, status=EXHAUSTED)
    assert not result.terminated


# T-F05-05 마지막 Tick ---------------------------------------------------------------


def test_last_tick_status_priority() -> None:
    """T-F05-05: `t = max_ticks`에서 EXTRACTED > EXHAUSTED > TIMED_OUT(DD-03)."""
    rules = make_rules(max_ticks=5)
    supply = Position(0, 4)
    spec, state = world(
        [
            agent("timed", 2, 2, energy=5),
            agent("exhausted", 0, 0, energy=1),
            agent("extracted", 4, 0, energy=1, inventory=1),
            agent("supplied", 0, 4, energy=1),
        ],
        {supply: Resource(SUPPLY, 1)},
        tick=4,
        rules=rules,
    )

    result = step(
        spec,
        state,
        {"timed": WAIT, "exhausted": WAIT, "extracted": EXTRACT, "supplied": COLLECT},
    )

    assert result.tick == 5
    after = {a.agent_id: (a.status, a.energy) for a in result.state.agents}
    assert after == {
        "timed": (TIMED_OUT, 4),
        "exhausted": (EXHAUSTED, 0),
        "extracted": (EXTRACTED, 1),
        "supplied": (TIMED_OUT, 20),  # 마지막 에너지로 보급 성공 후 시간 초과
    }
    assert (result.terminated, result.termination_reason) == (True, "MAX_TICKS")


def test_before_last_tick_nobody_times_out() -> None:
    rules = make_rules(max_ticks=5)
    spec, state = world([agent("a", 2, 2, energy=5)], tick=3, rules=rules)

    result = step(spec, state, {"a": WAIT})

    assert result.state.agent("a").status is ACTIVE
    assert not result.terminated
    assert result.termination_reason is None


# T-F05-06 점유 해제 시점 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("leaver", "leaver_action", "status"),
    [
        (agent("a", 4, 0, energy=50), EXTRACT, EXTRACTED),
        (agent("a", 4, 0, energy=1), WAIT, EXHAUSTED),
    ],
)
def test_cell_is_released_after_the_tick(
    leaver: AgentState, leaver_action: Action, status: AgentStatus
) -> None:
    """T-F05-06: 비활성이 되는 Tick에는 칸이 여전히 막히고, 다음 Tick부터 들어갈 수 있다(DD-04)."""
    spec, state = world([leaver, agent("b", 3, 0, energy=50)])

    first = step(spec, state, {"a": leaver_action, "b": Action.move(E)})

    assert first.state.agent("a").status is status
    blocked = record_of(first, "b")
    assert (blocked.outcome, blocked.position_after) == (Outcome.BLOCKED_OCCUPIED, Position(3, 0))

    second = step(spec, first.state, {"b": Action.move(E)})

    moved = record_of(second, "b")
    assert (moved.outcome, moved.position_after) == (Outcome.SUCCESS, EXIT_CELL)
    # 비활성 Agent는 기록에 없고 상태는 그대로 남는다.
    assert [r.agent_id for r in second.records] == ["b"]
    assert second.state.agent("a") == first.state.agent("a")


# T-F05-07 입력 계약 -------------------------------------------------------------------


def test_missing_action_for_active_agent_is_rejected() -> None:
    """T-F05-07: ACTIVE Agent의 행동이 빠지면 `ValueError`(DD-08)."""
    spec, state = world([agent("a", 0, 0), agent("b", 2, 2)])

    with pytest.raises(ValueError, match=r"행동이 없다: \['b'\]"):
        step(spec, state, {"a": WAIT})


@pytest.mark.parametrize("status", [EXTRACTED, EXHAUSTED, TIMED_OUT])
def test_action_for_inactive_agent_is_rejected(status: AgentStatus) -> None:
    """T-F05-07: 비활성 Agent의 행동이 들어 있으면 `ValueError`. 이후 행동 금지(PLAN §14.1)."""
    spec, state = world([agent("a", 0, 0), agent("b", 2, 2, status=status)])

    with pytest.raises(ValueError, match=r"ACTIVE Agent가 아닌 id의 행동.*\['b'\]"):
        step(spec, state, {"a": WAIT, "b": WAIT})


def test_unknown_agent_and_non_action_are_rejected() -> None:
    spec, state = world([agent("a", 0, 0)])

    with pytest.raises(ValueError, match="ACTIVE Agent가 아닌"):
        step(spec, state, {"a": WAIT, "zzz": WAIT})
    with pytest.raises(TypeError, match="Action이 아니다"):
        step(spec, state, {"a": {"type": "WAIT"}})  # type: ignore[dict-item]


def test_finished_state_is_rejected() -> None:
    """max_ticks에 도달했거나 ACTIVE가 없는 상태로는 더 진행하지 않는다."""
    rules = make_rules(max_ticks=5)
    spec, at_max = world([agent("a", 0, 0)], tick=5, rules=rules)
    with pytest.raises(ValueError, match="max_ticks"):
        step(spec, at_max, {"a": WAIT})

    spec, all_inactive = world([agent("a", 0, 0, status=EXTRACTED)], tick=2)
    with pytest.raises(ValueError, match="ACTIVE Agent가 없다"):
        step(spec, all_inactive, {})


def test_state_must_match_spec_agents() -> None:
    spec = make_spec(["a", "b"])
    state = WorldState.create(0, [agent("a", 0, 0)], {})

    with pytest.raises(ValueError, match="spec.agent_ids"):
        step(spec, state, {"a": WAIT})


@pytest.mark.parametrize(
    "agents",
    [
        [agent("a", 1, 1)],  # 벽
        [agent("a", 2, 2), agent("b", 2, 2)],  # 겹침
    ],
)
def test_invalid_active_positions_are_rejected(agents: list[AgentState]) -> None:
    spec, state = world(agents)

    with pytest.raises(ValueError, match="칸"):
        step(spec, state, {a.agent_id: WAIT for a in agents})


def test_inactive_agents_may_share_or_stand_anywhere() -> None:
    """비활성 Agent는 점유에서 빠졌으므로 다른 Agent와 같은 칸에 있어도 된다."""
    spec, state = world([agent("a", 4, 0, status=EXTRACTED), agent("b", 4, 0)])

    result = step(spec, state, {"b": WAIT})

    assert [r.agent_id for r in result.records] == ["b"]


def test_step_does_not_modify_inputs() -> None:
    cell = Position(2, 2)
    spec, state = world([agent("a", 2, 2)], {cell: Resource(LOOT, 1)})
    actions = {"a": COLLECT}
    state_copy, actions_copy = copy.deepcopy(state), dict(actions)

    step(spec, state, actions)

    assert state == state_copy
    assert actions == actions_copy


# T-F05-08 종료 --------------------------------------------------------------------


def test_all_inactive_before_max_ticks() -> None:
    """T-F05-08: `t < max_ticks`에서 모두 비활성 → `ALL_INACTIVE`."""
    spec, state = world([agent("a", 4, 0), agent("b", 2, 2, energy=1)])

    result = step(spec, state, {"a": EXTRACT, "b": WAIT})

    assert (result.terminated, result.termination_reason) == (True, "ALL_INACTIVE")
    assert result.state.active_ids() == ()


def test_max_ticks_three_times_out_everyone() -> None:
    """T-F05-08: `max_ticks=3`이면 3번째 Tick 뒤 `MAX_TICKS`, ACTIVE였던 Agent는 모두 TIMED_OUT."""
    rules = make_rules(max_ticks=3)
    spec, state = world([agent("a", 0, 0), agent("b", 2, 2), agent("c", 0, 4)], rules=rules)

    results: list[TickResult] = []
    while not results or not results[-1].terminated:
        current = results[-1].state if results else state
        results.append(step(spec, current, dict.fromkeys(current.active_ids(), WAIT)))

    assert [r.tick for r in results] == [1, 2, 3]
    assert [r.termination_reason for r in results] == [None, None, "MAX_TICKS"]
    assert {a.agent_id: a.status for a in results[-1].state.agents} == dict.fromkeys(
        "abc", TIMED_OUT
    )


def test_max_ticks_wins_even_if_everyone_left() -> None:
    """마지막 Tick에 전원이 탈출·소진해도 이유는 `MAX_TICKS`(F05 구현 단계 4)."""
    rules = make_rules(max_ticks=4)
    spec, state = world([agent("a", 4, 0), agent("b", 2, 2, energy=1)], tick=3, rules=rules)

    result = step(spec, state, {"a": EXTRACT, "b": WAIT})

    assert result.state.active_ids() == ()
    assert result.termination_reason == "MAX_TICKS"


# T-F05-09 우선순위 ---------------------------------------------------------------------


def test_priority_is_reproducible_and_formula() -> None:
    """T-F05-09: 같은 `(collision_seed, t)`면 같은 순서이고, DD-07의 정렬 키를 따른다."""
    seed = derive_seed(2026, "collision")
    spec = make_spec(["agent_01", "agent_02", "agent_03"], seed=seed)
    same_seed = make_spec(["agent_03", "agent_01", "agent_02"], make_rules(max_ticks=7), seed)

    for t in range(1, 51):
        keys = {i: (derive_seed(seed, t, i), i) for i in spec.agent_ids}
        expected = tuple(sorted(spec.agent_ids, key=keys.__getitem__))
        assert collision_priority(spec, t) == expected
        assert collision_priority(same_seed, t) == expected  # 규칙·입력 순서와 무관


def test_priority_golden_value() -> None:
    """인코딩(`derive_seed`)이나 정렬 키가 바뀌면 실패한다."""
    spec = make_spec(["agent_01", "agent_02", "agent_03"], seed=derive_seed(2026, "collision"))

    assert [collision_priority(spec, t) for t in (1, 2, 3)] == [
        ("agent_02", "agent_01", "agent_03"),
        ("agent_01", "agent_03", "agent_02"),
        ("agent_03", "agent_02", "agent_01"),
    ]


def test_every_agent_is_first_sometimes() -> None:
    """T-F05-09: Tick 1~300에서 각 Agent가 1순위인 Tick이 각각 1번 이상."""
    for seed in (0, 1, derive_seed(42, "collision")):
        spec = make_spec(["agent_01", "agent_02", "agent_03"], seed=seed)
        firsts = Counter(collision_priority(spec, t)[0] for t in range(1, 301))
        assert set(firsts) == set(spec.agent_ids)
        assert min(firsts.values()) >= 50  # 균등이면 각 100번 안팎


def test_priority_includes_inactive_agents_and_decides_collisions() -> None:
    """우선순위는 비활성 Agent까지 전체 id를 담고, 충돌 승자는 `result.priority`에서 앞선 쪽이다."""
    winners = Counter[str]()
    for t in range(1, 41):
        spec, state = world(
            [agent("a", 1, 2), agent("b", 3, 2), agent("z", 4, 4, status=EXHAUSTED)],
            tick=t - 1,
            seed=7,
        )
        result = step(spec, state, {"a": Action.move(E), "b": Action.move(W)})

        assert result.priority == collision_priority(spec, t)
        assert sorted(result.priority) == ["a", "b", "z"]
        winner = min(("a", "b"), key=result.priority.index)
        assert record_of(result, winner).outcome is Outcome.SUCCESS
        winners[winner] += 1
    assert set(winners) == {"a", "b"}  # 우선순위가 Tick마다 바뀐다


# T-F05-10 입력 순서 무관 ------------------------------------------------------------------


def random_actions(rng: DeterministicRng, state: WorldState) -> dict[str, Action]:
    """ACTIVE Agent마다 무작위 행동. 충돌이 충분히 나도록 2/3는 MOVE 4개 중에서 고른다."""
    moves = CANDIDATE_ACTIONS[:4]
    return {
        agent_id: rng.choice(moves if rng.randbelow(3) else CANDIDATE_ACTIONS)
        for agent_id in state.active_ids()
    }


def crowded_world() -> tuple[WorldSpec, WorldState]:
    """5×5 맵에 Agent 5명. 무작위 행동에서도 같은 칸 경쟁이 자주 난다."""
    cells = [(0, 0), (2, 0), (2, 2), (4, 2), (0, 4)]
    agents = [agent(f"agent_{i}", x, y, energy=30) for i, (x, y) in enumerate(cells)]
    resources = {Position(1, 0): Resource(LOOT, 2), Position(4, 4): Resource(SUPPLY, 3)}
    return world(agents, resources, rules=make_rules(max_ticks=40), seed=5)


def draft_world() -> tuple[WorldSpec, WorldState]:
    return generate_world(load_scenario_config(CONFIG), root_seed=42)


@pytest.mark.parametrize(
    ("make_world", "rng_seeds", "min_collisions"),
    [(draft_world, range(1), 0), (crowded_world, range(10), 20)],
)
def test_action_insertion_order_does_not_matter(
    make_world: Callable[[], tuple[WorldSpec, WorldState]],
    rng_seeds: range,
    min_collisions: int,
) -> None:
    """T-F05-10: 행동 맵 삽입 순서를 뒤집어도 `TickResult`(체크섬 포함)가 같다.

    무작위 행동으로 끝까지 진행하며 매 Tick 두 순서를 비교한다. 초안 맵(시드 42)은 Agent끼리 멀어
    충돌이 거의 없으므로, 우선순위가 실제로 승자를 가르는 붐비는 맵을 행동 시드 10개로 같이 돌린다.
    """
    ticks = collisions = 0
    for rng_seed in rng_seeds:
        spec, state = make_world()
        rng = DeterministicRng(rng_seed)
        while True:
            actions = random_actions(rng, state)
            forward = step(spec, state, actions)
            backward = step(spec, state, dict(reversed(list(actions.items()))))
            assert forward == backward
            assert forward.checksum == backward.checksum
            ticks += 1
            collisions += sum(r.outcome is Outcome.COLLISION_LOST for r in forward.records)
            if forward.terminated:
                break
            state = forward.state
    assert ticks >= 30
    assert collisions >= min_collisions


def test_checksum_matches_state() -> None:
    spec, state = world([agent("a", 2, 2)], {Position(2, 2): Resource(LOOT, 2)})

    result = step(spec, state, {"a": COLLECT})

    assert result.checksum == state_checksum(static_hash(spec), result.state)


def test_static_hash_cache_follows_spec() -> None:
    """spec을 번갈아 넘겨도 체크섬은 매번 그 spec의 `static_hash`로 계산된다(캐시가 새지 않음)."""
    _, state = world([agent("a", 2, 2)])
    specs = [make_spec(["a"], seed=1), make_spec(["a"], seed=2), make_spec(["a"], seed=1)]

    checksums = []
    for spec in [*specs, *specs]:
        result = step(spec, state, {"a": WAIT})
        assert result.checksum == state_checksum(static_hash(spec), result.state)
        checksums.append(result.checksum)
    assert checksums[0] == checksums[2] != checksums[1]


# T-F05-13 스크립트 에피소드 ---------------------------------------------------------------

# runner(0,4)가 (0,2)·(2,0)의 LOOT를 모아 탈출구 (4,0)으로 나간다. waiter(4,4)는 계속 WAIT.
RUNNER_SCRIPT = (
    Action.move(N),
    Action.move(N),
    COLLECT,  # (0,2)
    Action.move(N),
    Action.move(N),
    Action.move(E),
    Action.move(E),
    COLLECT,  # (2,0)
    Action.move(E),
    Action.move(E),
    EXTRACT,  # (4,0), Tick 11
)


def run_episode(
    spec: WorldSpec,
    state: WorldState,
    choose: Callable[[WorldState], dict[str, Action]],
) -> list[TickResult]:
    results: list[TickResult] = []
    while not results or not results[-1].terminated:
        current = results[-1].state if results else state
        results.append(step(spec, current, choose(current)))
    return results


@pytest.mark.parametrize(
    ("initial_energy", "max_ticks"),
    [(100, 200), (100, 100), (100, 30), (12, 200)],
)
def test_scripted_episode(initial_energy: int, max_ticks: int) -> None:
    """T-F05-13: 미리 정한 행동만으로 에피소드를 끝까지 진행한다(PLAN Phase 1 완료 기준)."""
    rules = make_rules(max_ticks=max_ticks, initial_energy=initial_energy)
    loot = {Position(0, 2): Resource(LOOT, 1), Position(2, 0): Resource(LOOT, 1)}
    spec, state = world(
        [
            agent("runner", 0, 4, energy=initial_energy),
            agent("waiter", 4, 4, energy=initial_energy),
        ],
        loot,
        rules=rules,
    )

    def choose(current: WorldState) -> dict[str, Action]:
        actions = {}
        if "runner" in current.active_ids():
            actions["runner"] = RUNNER_SCRIPT[current.tick]
        if "waiter" in current.active_ids():
            actions["waiter"] = WAIT
        return actions

    results = run_episode(spec, state, choose)
    final = results[-1].state

    # runner: Tick 11에 탈출. Tick 1~10에 1씩 쓰고 탈출 Tick에는 쓰지 않는다.
    runner = final.agent("runner")
    assert (runner.status, runner.inventory, runner.position) == (EXTRACTED, 2, EXIT_CELL)
    assert runner.energy == initial_energy - 10
    assert all(r.outcome is Outcome.SUCCESS for res in results for r in res.records)
    assert dict(final.resources) == {}

    # waiter: 에너지가 먼저 떨어지면(초기 에너지 ≤ max_ticks) EXHAUSTED, 아니면 TIMED_OUT.
    waiter = final.agent("waiter")
    if initial_energy <= max_ticks:
        expected_waiter = (EXHAUSTED, 0)
        expected_ticks = initial_energy
    else:
        expected_waiter = (TIMED_OUT, initial_energy - max_ticks)
        expected_ticks = max_ticks
    assert (waiter.status, waiter.energy) == expected_waiter
    assert final.tick == len(results) == expected_ticks
    expected_reason = "MAX_TICKS" if expected_ticks == max_ticks else "ALL_INACTIVE"
    assert results[-1].termination_reason == expected_reason
    assert [r.terminated for r in results[:-1]] == [False] * (len(results) - 1)

    weights = ScoreWeights()
    assert (score(runner, weights), score(waiter, weights)) == (40, 0)
