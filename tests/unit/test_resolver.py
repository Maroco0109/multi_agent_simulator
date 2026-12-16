"""F03 행동 검증·충돌 해소 인수 테스트 (T-F03-02 ~ T-F03-07)."""

import itertools
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

import pytest

from mas_sandbox.core.actions import CANDIDATE_ACTIONS, Action, LocalView, Outcome
from mas_sandbox.core.actions import precondition_failure as precondition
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
from mas_sandbox.core.resolver import Resolution, WorldView, resolve
from mas_sandbox.core.rng import DeterministicRng

N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
WAIT = Action.wait()
TILES = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}

# 5×5 테스트 맵. 벽 (1,1)·(3,3), 탈출구 (4,0).
MAP_5X5 = (
    "....X",
    ".#...",
    ".....",
    "...#.",
    ".....",
)


def make_grid(rows: Sequence[str]) -> GridMap:
    tiles = tuple(tuple(TILES[c] for c in row) for row in rows)
    return GridMap(len(rows[0]), len(rows), tiles)


def make_spec(grid: GridMap, agent_ids: Iterable[str]) -> WorldSpec:
    rules = Rules(
        max_ticks=200,
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=3,
    )
    return WorldSpec(grid, rules, tuple(agent_ids), collision_seed=0)


def agent(
    agent_id: str,
    x: int,
    y: int,
    *,
    energy: int = 50,
    status: AgentStatus = AgentStatus.ACTIVE,
) -> AgentState:
    return AgentState(agent_id, Position(x, y), energy=energy, inventory=0, status=status)


def world(
    agents: Sequence[AgentState],
    resources: Mapping[Position, Resource] | None = None,
    rows: Sequence[str] = MAP_5X5,
) -> tuple[WorldSpec, WorldState]:
    spec = make_spec(make_grid(rows), (a.agent_id for a in agents))
    return spec, WorldState.create(0, agents, resources or {})


def outcomes(result: Mapping[str, Resolution]) -> dict[str, Outcome]:
    return {agent_id: r.outcome for agent_id, r in result.items()}


def check(spec: WorldSpec, state: WorldState, agent_id: str, action: Action) -> Outcome | None:
    return precondition(WorldView(spec, state, agent_id), action)


# T-F03-02 ---------------------------------------------------------------------


def test_world_view_satisfies_local_view() -> None:
    spec, state = world([agent("a", 0, 0)])
    view: LocalView = WorldView(spec, state, "a")

    assert view.self_position() == Position(0, 0)
    assert view.self_energy() == 50
    assert view.max_energy() == 100


def test_out_of_bounds() -> None:
    """T-F03-02: `(0,0)`에서 MOVE N → OUT_OF_BOUNDS. 네 경계 모두."""
    spec, state = world([agent("a", 0, 0), agent("b", 4, 4)])

    assert check(spec, state, "a", Action.move(N)) is Outcome.OUT_OF_BOUNDS
    assert check(spec, state, "a", Action.move(W)) is Outcome.OUT_OF_BOUNDS
    assert check(spec, state, "b", Action.move(S)) is Outcome.OUT_OF_BOUNDS
    assert check(spec, state, "b", Action.move(E)) is Outcome.OUT_OF_BOUNDS
    assert check(spec, state, "a", Action.move(E)) is None
    assert check(spec, state, "a", Action.move(S)) is None


def test_blocked_wall() -> None:
    """T-F03-02: 벽 쪽 이동 → BLOCKED_WALL. 벽 (1,1)을 네 방향에서."""
    spec, state = world(
        [agent("n", 1, 0), agent("e", 2, 1), agent("s", 1, 2), agent("w", 0, 1)],
    )

    assert check(spec, state, "n", Action.move(S)) is Outcome.BLOCKED_WALL
    assert check(spec, state, "e", Action.move(W)) is Outcome.BLOCKED_WALL
    assert check(spec, state, "s", Action.move(N)) is Outcome.BLOCKED_WALL
    assert check(spec, state, "w", Action.move(E)) is Outcome.BLOCKED_WALL


def test_move_onto_exit_and_resource_is_allowed() -> None:
    """EXIT 칸과 자원이 있는 칸은 통과 가능하다."""
    resources = {Position(0, 1): Resource(ResourceType.LOOT, 1)}
    spec, state = world([agent("a", 3, 0), agent("b", 0, 0)], resources)

    assert check(spec, state, "a", Action.move(E)) is None  # (4,0) EXIT
    assert check(spec, state, "b", Action.move(S)) is None  # (0,1) LOOT


def test_collect_preconditions() -> None:
    """T-F03-02: 자원 없음 → NO_RESOURCE. 에너지 100 SUPPLY → SUPPLY_FULL, LOOT → 성공."""
    supply, loot = Position(2, 2), Position(3, 2)
    resources = {supply: Resource(ResourceType.SUPPLY, 2), loot: Resource(ResourceType.LOOT, 1)}
    spec, state = world(
        [
            agent("bare", 0, 0, energy=100),
            agent("full_supply", 2, 2, energy=100),
            agent("full_loot", 3, 2, energy=100),
        ],
        resources,
    )

    assert check(spec, state, "bare", Action.collect()) is Outcome.NO_RESOURCE
    assert check(spec, state, "full_supply", Action.collect()) is Outcome.SUPPLY_FULL
    assert check(spec, state, "full_loot", Action.collect()) is None


def test_supply_collect_below_max_energy() -> None:
    """에너지가 max_energy보다 1이라도 낮으면 SUPPLY를 수집할 수 있다(DD-05)."""
    resources = {Position(2, 2): Resource(ResourceType.SUPPLY, 1)}
    spec, state = world([agent("a", 2, 2, energy=99)], resources)

    assert check(spec, state, "a", Action.collect()) is None


def test_extract_preconditions() -> None:
    """T-F03-02: 탈출구 아닌 칸 EXTRACT → NOT_ON_EXIT. 탈출구 위면 통과. WAIT은 항상 통과."""
    spec, state = world([agent("off", 0, 0), agent("on", 4, 0)])

    assert check(spec, state, "off", Action.extract()) is Outcome.NOT_ON_EXIT
    assert check(spec, state, "on", Action.extract()) is None
    assert check(spec, state, "off", WAIT) is None


def test_static_failures_through_resolve_apply_wait() -> None:
    """T-F03-02를 `resolve()`로도: 실패의 applied는 WAIT, 성공은 제출한 행동 그대로."""
    resources = {Position(2, 2): Resource(ResourceType.SUPPLY, 1)}
    spec, state = world(
        [
            agent("a", 0, 0),
            agent("b", 1, 0),
            agent("c", 2, 2, energy=100),
            agent("d", 2, 4),
            agent("e", 4, 0),
        ],
        resources,
    )
    actions = {
        "a": Action.move(N),
        "b": Action.move(S),
        "c": Action.collect(),
        "d": Action.extract(),
        "e": Action.extract(),
    }

    result = resolve(spec, state, actions, priority=sorted(actions))

    assert outcomes(result) == {
        "a": Outcome.OUT_OF_BOUNDS,
        "b": Outcome.BLOCKED_WALL,
        "c": Outcome.SUPPLY_FULL,
        "d": Outcome.NOT_ON_EXIT,
        "e": Outcome.SUCCESS,
    }
    for agent_id, r in result.items():
        assert r.submitted == actions[agent_id]
        assert r.applied == (r.submitted if r.outcome is Outcome.SUCCESS else WAIT)


# T-F03-03 ---------------------------------------------------------------------


def test_occupied_by_active_agent() -> None:
    """T-F03-03: ACTIVE Agent가 있는 칸 → BLOCKED_OCCUPIED. 행동을 내지 않은 Agent도 막는다."""
    spec, state = world([agent("a", 2, 2), agent("b", 3, 2)])

    assert check(spec, state, "a", Action.move(E)) is Outcome.BLOCKED_OCCUPIED
    result = resolve(spec, state, {"a": Action.move(E)}, priority=["a", "b"])
    assert outcomes(result) == {"a": Outcome.BLOCKED_OCCUPIED}


@pytest.mark.parametrize(
    "status", [AgentStatus.EXHAUSTED, AgentStatus.EXTRACTED, AgentStatus.TIMED_OUT]
)
def test_cell_left_by_inactive_agent_is_free(status: AgentStatus) -> None:
    """T-F03-03: 이전 Tick에 비활성화된 Agent가 남긴 칸으로는 이동할 수 있다(DD-04)."""
    spec, state = world([agent("a", 2, 2), agent("gone", 3, 2, status=status)])

    assert check(spec, state, "a", Action.move(E)) is None
    result = resolve(spec, state, {"a": Action.move(E)}, priority=["gone", "a"])
    assert outcomes(result) == {"a": Outcome.SUCCESS}


def test_agent_does_not_block_itself() -> None:
    """자기 자리는 점유로 보지 않는다(WAIT·COLLECT·EXTRACT는 제자리 행동)."""
    spec, state = world([agent("a", 4, 0)])
    view = WorldView(spec, state, "a")

    assert view.is_occupied(Position(4, 0)) is False
    assert check(spec, state, "a", Action.extract()) is None


# T-F03-04 ---------------------------------------------------------------------


def test_two_way_collision_priority_decides() -> None:
    """T-F03-04: a, b가 같은 빈 칸으로, priority `(b, a)` → b SUCCESS, a COLLISION_LOST."""
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2)])
    actions = {"a": Action.move(E), "b": Action.move(W)}  # 둘 다 (2,2)로

    result = resolve(spec, state, actions, priority=("b", "a"))

    assert outcomes(result) == {"a": Outcome.COLLISION_LOST, "b": Outcome.SUCCESS}
    assert result["a"].applied == WAIT
    assert result["b"].applied == Action.move(W)

    flipped = resolve(spec, state, actions, priority=("a", "b"))
    assert outcomes(flipped) == {"a": Outcome.SUCCESS, "b": Outcome.COLLISION_LOST}


@pytest.mark.parametrize("priority", list(itertools.permutations(["a", "b", "c", "z"])))
def test_three_way_collision_single_winner(priority: tuple[str, ...]) -> None:
    """T-F03-04: 셋이 경쟁하면 priority에서 경쟁자 중 첫 Agent만 성공한다.

    경쟁하지 않는 z가 priority 맨 앞에 와도 승자는 경쟁자 중에서 정해진다.
    """
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2), agent("c", 2, 3), agent("z", 0, 4)])
    actions = {"a": Action.move(E), "b": Action.move(W), "c": Action.move(N), "z": WAIT}

    result = resolve(spec, state, actions, priority)

    winner = next(agent_id for agent_id in priority if agent_id in {"a", "b", "c"})
    expected = {i: Outcome.COLLISION_LOST for i in ("a", "b", "c")}
    expected[winner] = Outcome.SUCCESS
    expected["z"] = Outcome.SUCCESS
    assert outcomes(result) == expected


def test_priority_only_matters_for_collisions() -> None:
    """충돌이 없으면 priority를 어떻게 줘도 결과가 같다."""
    spec, state = world([agent("a", 0, 2), agent("b", 4, 2)])
    actions = {"a": Action.move(E), "b": Action.move(W)}  # (1,2), (3,2): 서로 다른 칸

    for priority in (("a", "b"), ("b", "a")):
        assert outcomes(resolve(spec, state, actions, priority)) == {
            "a": Outcome.SUCCESS,
            "b": Outcome.SUCCESS,
        }


def test_contest_for_occupied_cell_is_blocked_not_collision() -> None:
    """Tick 시작 시 점유된 칸을 둘이 노리면 둘 다 BLOCKED_OCCUPIED이고 COLLISION_LOST는 없다.

    전제조건은 목적지만 보므로, 같은 칸을 노린 Agent들은 모두 통과하거나 모두 실패한다.
    """
    spec, state = world([agent("a", 1, 0), agent("b", 0, 1), agent("c", 0, 0)])
    actions = {"a": Action.move(W), "b": Action.move(N)}  # 둘 다 c가 있는 (0,0)으로

    result = resolve(spec, state, actions, ("a", "b", "c"))

    assert outcomes(result) == {"a": Outcome.BLOCKED_OCCUPIED, "b": Outcome.BLOCKED_OCCUPIED}


# T-F03-05 ---------------------------------------------------------------------


def test_swap_is_blocked() -> None:
    """T-F03-05: a↔b 위치 교환 → 둘 다 BLOCKED_OCCUPIED."""
    spec, state = world([agent("a", 1, 2), agent("b", 2, 2)])
    actions = {"a": Action.move(E), "b": Action.move(W)}

    for priority in (("a", "b"), ("b", "a")):
        result = resolve(spec, state, actions, priority)
        assert outcomes(result) == {
            "a": Outcome.BLOCKED_OCCUPIED,
            "b": Outcome.BLOCKED_OCCUPIED,
        }
        assert all(r.applied == WAIT for r in result.values())


def test_chain_move_is_blocked() -> None:
    """T-F03-05: a가 b의 칸으로, b는 빈 칸으로 → b SUCCESS, a BLOCKED_OCCUPIED."""
    spec, state = world([agent("a", 0, 2), agent("b", 1, 2)])
    actions = {"a": Action.move(E), "b": Action.move(E)}

    for priority in (("a", "b"), ("b", "a")):
        assert outcomes(resolve(spec, state, actions, priority)) == {
            "a": Outcome.BLOCKED_OCCUPIED,
            "b": Outcome.SUCCESS,
        }


def test_rotation_cycle_is_blocked() -> None:
    """네 Agent가 2×2에서 한 칸씩 도는 순환 이동도 모두 BLOCKED_OCCUPIED."""
    spec, state = world([agent("a", 0, 3), agent("b", 1, 3), agent("c", 1, 4), agent("d", 0, 4)])
    actions = {"a": Action.move(E), "b": Action.move(S), "c": Action.move(W), "d": Action.move(N)}

    result = resolve(spec, state, actions, priority=("a", "b", "c", "d"))

    assert set(outcomes(result).values()) == {Outcome.BLOCKED_OCCUPIED}


def test_vacated_cell_still_blocks_collision_contenders() -> None:
    """b가 떠나는 칸을 a와 c가 같이 노리면, 경쟁이 아니라 둘 다 BLOCKED_OCCUPIED다."""
    spec, state = world([agent("a", 1, 2), agent("b", 2, 2), agent("c", 3, 2)])
    actions = {"a": Action.move(E), "b": Action.move(N), "c": Action.move(W)}

    result = resolve(spec, state, actions, priority=("c", "b", "a"))

    assert outcomes(result) == {
        "a": Outcome.BLOCKED_OCCUPIED,
        "b": Outcome.SUCCESS,
        "c": Outcome.BLOCKED_OCCUPIED,
    }


# T-F03-06 ---------------------------------------------------------------------


def test_action_insertion_order_does_not_matter() -> None:
    """T-F03-06: 3 Agent 행동 맵의 삽입 순서 6가지가 모두 같은 결과·같은 키 순서를 낸다."""
    resources = {Position(0, 2): Resource(ResourceType.LOOT, 1)}
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2), agent("c", 0, 2)], resources)
    # a·b는 (2,2)로 경쟁, c는 a의 칸으로(막힘). priority는 b가 a보다 앞선다.
    actions = {"a": Action.move(E), "b": Action.move(W), "c": Action.move(E)}
    priority = ("c", "b", "a")

    results = []
    for order in itertools.permutations(actions):
        shuffled = {agent_id: actions[agent_id] for agent_id in order}
        result = resolve(spec, state, shuffled, priority)
        results.append((list(result), result))

    keys, first = results[0]
    assert keys == ["a", "b", "c"]
    assert outcomes(first) == {
        "a": Outcome.COLLISION_LOST,
        "b": Outcome.SUCCESS,
        "c": Outcome.BLOCKED_OCCUPIED,
    }
    assert all(r == (keys, first) for r in results)


# resolve 입력 검사 -----------------------------------------------------------------


def test_resolve_rejects_inactive_or_unknown_agent() -> None:
    spec, state = world([agent("a", 0, 0), agent("gone", 1, 0, status=AgentStatus.EXHAUSTED)])

    with pytest.raises(ValueError, match="gone"):
        resolve(spec, state, {"a": WAIT, "gone": WAIT}, priority=("a", "gone"))
    with pytest.raises(ValueError, match="ghost"):
        resolve(spec, state, {"ghost": WAIT}, priority=("ghost",))


def test_resolve_rejects_bad_priority() -> None:
    spec, state = world([agent("a", 0, 0), agent("b", 4, 4)])
    actions = {"a": WAIT, "b": WAIT}

    with pytest.raises(ValueError, match="priority에 없는"):
        resolve(spec, state, actions, priority=("a",))
    with pytest.raises(ValueError, match="중복"):
        resolve(spec, state, actions, priority=("a", "b", "a"))


def test_resolve_rejects_non_action() -> None:
    spec, state = world([agent("a", 0, 0)])

    with pytest.raises(TypeError):
        resolve(spec, state, {"a": {"type": "WAIT"}}, priority=("a",))  # type: ignore[dict-item]


def test_resolve_rejects_string_priority() -> None:
    """문자열 하나를 priority로 주면 글자 단위 id가 되므로 `TypeError`다."""
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2)])

    with pytest.raises(TypeError):
        resolve(spec, state, {"a": Action.move(E), "b": Action.move(W)}, priority="ba")


def test_resolve_empty_actions() -> None:
    spec, state = world([agent("a", 0, 0)])

    assert resolve(spec, state, {}, priority=("a",)) == {}


def test_resolve_does_not_modify_inputs() -> None:
    spec, state = world([agent("a", 1, 2), agent("b", 3, 2)])
    actions = {"b": Action.move(W), "a": Action.move(E)}
    before = (dict(actions), state.agents, dict(state.resources))

    resolve(spec, state, actions, priority=["b", "a"])

    assert (dict(actions), state.agents, dict(state.resources)) == before
    assert list(actions) == ["b", "a"]


# T-F03-07 ---------------------------------------------------------------------

STATUSES = (AgentStatus.EXHAUSTED, AgentStatus.EXTRACTED, AgentStatus.TIMED_OUT)


def random_case(
    rng: DeterministicRng,
) -> tuple[WorldSpec, WorldState, dict[str, Action], list[str]]:
    """무작위 5×5 상태 하나와 ACTIVE Agent 행동, 우선순위.

    칸은 벽 20%·탈출구 10%·빈칸 70%, Agent 2~6명(ACTIVE 75%), 자원은 열린 칸의 1/3.
    충돌 사례가 충분히 나오도록 행동의 2/3는 MOVE 4개 중에서, 나머지는 후보 7개 중에서 고른다.
    """
    while True:
        rows = ["".join(rng.choice("##X.......") for _ in range(5)) for _ in range(5)]
        open_cells = [Position(x, y) for y in range(5) for x in range(5) if rows[y][x] != "#"]
        if len(open_cells) >= 2:
            break
    grid = make_grid(rows)
    n_agents = 2 + rng.randbelow(min(6, len(open_cells)) - 1)
    cells = rng.shuffle(open_cells)
    agents = []
    for i, cell in enumerate(cells[:n_agents]):
        status = AgentStatus.ACTIVE if rng.randbelow(4) else rng.choice(STATUSES)
        energy = rng.choice((1, 50, 99, 100))
        agents.append(AgentState(f"agent_{i}", cell, energy=energy, inventory=0, status=status))
    resources = {
        cell: Resource(rng.choice((ResourceType.SUPPLY, ResourceType.LOOT)), 1 + rng.randbelow(3))
        for cell in open_cells
        if rng.randbelow(3) == 0
    }
    spec = make_spec(grid, (a.agent_id for a in agents))
    state = WorldState.create(0, agents, resources)
    actions = {
        agent_id: rng.choice(CANDIDATE_ACTIONS[:4] if rng.randbelow(3) else CANDIDATE_ACTIONS)
        for agent_id in state.active_ids()
    }
    priority = rng.shuffle(spec.agent_ids)
    return spec, state, actions, priority


def expected_failure(
    spec: WorldSpec, state: WorldState, agent_id: str, action: Action
) -> Outcome | None:
    """`precondition_failure`를 쓰지 않고 상태에서 직접 계산한 정적 실패(T-F03-07의 독립 기준)."""
    me = state.agent(agent_id)
    here = me.position
    if action.direction is not None:
        target = here.moved(action.direction)
        if not (0 <= target.x < spec.grid.width and 0 <= target.y < spec.grid.height):
            return Outcome.OUT_OF_BOUNDS
        if spec.grid.tiles[target.y][target.x] is TileType.WALL:
            return Outcome.BLOCKED_WALL
        others = [a for a in state.agents if a.agent_id != agent_id]
        if any(a.position == target and a.status is AgentStatus.ACTIVE for a in others):
            return Outcome.BLOCKED_OCCUPIED
        return None
    if action == Action.collect():
        if here not in state.resources:
            return Outcome.NO_RESOURCE
        is_supply = state.resources[here].type is ResourceType.SUPPLY
        return Outcome.SUPPLY_FULL if is_supply and me.energy == 100 else None
    if action == Action.extract():
        return None if spec.grid.tiles[here.y][here.x] is TileType.EXIT else Outcome.NOT_ON_EXIT
    return None


def test_random_resolution_properties() -> None:
    """T-F03-07: 무작위 5×5 상태·행동 500개에서 충돌 해소의 성질을 확인한다.

    - 성공한 이동의 목적지는 서로 다르다.
    - 성공한 이동은 벽·맵 밖·Tick 시작 시 다른 ACTIVE Agent가 있던 칸으로 가지 않는다.
    - Invalid Outcome은 상태에서 직접 계산한 실패 이유(`expected_failure`)와 같고, SUCCESS·
      COLLISION_LOST는 정적 실패가 없을 때만 나온다. 성공한 COLLECT는 자원 위, EXTRACT는
      탈출구 위다. COLLISION_LOST는 같은 칸을 노린 priority 더 높은 성공자가 있을 때만 나온다.
    - applied는 성공이면 제출 행동, 아니면 WAIT.
    """
    rng = DeterministicRng(20261216)
    seen: Counter[Outcome] = Counter()
    for _ in range(500):
        spec, state, actions, priority = random_case(rng)
        result = resolve(spec, state, actions, priority)

        assert list(result) == sorted(actions)
        rank = {agent_id: i for i, agent_id in enumerate(priority)}
        start = {a.agent_id: a.position for a in state.agents}
        active_cells = {a.position for a in state.agents if a.status is AgentStatus.ACTIVE}
        targets: dict[str, Position] = {}
        for agent_id, action in actions.items():
            if action.direction is not None:
                targets[agent_id] = start[agent_id].moved(action.direction)

        winners: dict[Position, str] = {}
        for agent_id, r in result.items():
            seen[r.outcome] += 1
            assert r.submitted == actions[agent_id]
            assert r.applied == (r.submitted if r.outcome is Outcome.SUCCESS else WAIT)
            failure = expected_failure(spec, state, agent_id, r.submitted)
            if r.outcome in (Outcome.SUCCESS, Outcome.COLLISION_LOST):
                assert failure is None
            else:
                assert r.outcome is failure
            if r.outcome is not Outcome.SUCCESS:
                continue
            if agent_id in targets:
                target = targets[agent_id]
                assert target not in winners, "성공한 이동의 목적지가 겹친다"
                winners[target] = agent_id
                assert spec.grid.in_bounds(target)
                assert spec.grid.tile_at(target) is not TileType.WALL
                assert target not in active_cells
            elif r.submitted == Action.collect():
                assert start[agent_id] in state.resources
            elif r.submitted == Action.extract():
                assert spec.grid.tile_at(start[agent_id]) is TileType.EXIT

        for agent_id, r in result.items():
            if r.outcome is Outcome.COLLISION_LOST:
                winner = winners[targets[agent_id]]
                assert rank[winner] < rank[agent_id]

    # 빈 통과가 아니도록 모든 Outcome이 실제로 나왔는지 확인한다.
    assert set(seen) == set(Outcome), seen
    assert seen[Outcome.COLLISION_LOST] >= 10, seen
