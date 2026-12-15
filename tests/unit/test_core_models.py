"""F01 도메인 모델 인수 테스트 (T-F01-01, T-F01-02)와 모델 계약 검사."""

import copy
import dataclasses
import pickle

import pytest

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
    yx_key,
)

E, W, X = TileType.EMPTY, TileType.WALL, TileType.EXIT


def make_agent(
    agent_id: str, x: int, y: int, status: AgentStatus = AgentStatus.ACTIVE
) -> AgentState:
    return AgentState(agent_id, Position(x, y), energy=100, inventory=0, status=status)


def make_rules() -> Rules:
    return Rules(
        max_ticks=200,
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=3,
    )


def make_grid() -> GridMap:
    return GridMap(3, 2, ((E, W, X), (E, E, E)))


# T-F01-01 ---------------------------------------------------------------------


def test_direction_offsets_and_order() -> None:
    """T-F01-01: N=(0,-1), E=(1,0), S=(0,1), W=(-1,0)이고 순서는 N, E, S, W."""
    offsets = {d: (d.dx, d.dy) for d in Direction}

    assert offsets == {
        Direction.N: (0, -1),
        Direction.E: (1, 0),
        Direction.S: (0, 1),
        Direction.W: (-1, 0),
    }
    assert tuple(Direction) == (Direction.N, Direction.E, Direction.S, Direction.W)


def test_position_moved_uses_direction_offsets() -> None:
    """y는 아래로 증가한다(DD-01): N은 y-1, S는 y+1."""
    p = Position(2, 5)

    assert p.moved(Direction.N) == Position(2, 4)
    assert p.moved(Direction.E) == Position(3, 5)
    assert p.moved(Direction.S) == Position(2, 6)
    assert p.moved(Direction.W) == Position(1, 5)
    assert isinstance(p.moved(Direction.N), Position)


# T-F01-02 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("obj", "field"),
    [
        (Resource(ResourceType.SUPPLY, 1), "amount"),
        (make_agent("agent_01", 0, 0), "energy"),
        (make_grid(), "tiles"),
        (make_rules(), "max_ticks"),
        (WorldSpec(make_grid(), make_rules(), ("agent_01",), 0), "collision_seed"),
        (WorldState.create(0, [], {}), "tick"),
    ],
)
def test_field_assignment_raises_frozen_instance_error(obj: object, field: str) -> None:
    """T-F01-02: 모든 모델 dataclass는 필드 대입 시 FrozenInstanceError."""
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(obj, field, 1)


def test_state_resources_mapping_is_read_only() -> None:
    """T-F01-02: state.resources[p] = ... 은 TypeError."""
    state = WorldState.create(0, [], {Position(1, 1): Resource(ResourceType.LOOT, 1)})

    with pytest.raises(TypeError):
        state.resources[Position(1, 1)] = Resource(ResourceType.LOOT, 5)  # type: ignore[index]
    with pytest.raises(TypeError):
        del state.resources[Position(1, 1)]  # type: ignore[attr-defined]


def test_create_copies_inputs() -> None:
    """T-F01-02: create()에 넘긴 dict·list를 나중에 바꿔도 상태는 그대로다."""
    resources = {Position(1, 1): Resource(ResourceType.SUPPLY, 1)}
    agents = [make_agent("agent_01", 0, 0)]
    state = WorldState.create(0, agents, resources)

    resources[Position(2, 2)] = Resource(ResourceType.LOOT, 1)
    resources[Position(1, 1)] = Resource(ResourceType.LOOT, 9)
    agents.append(make_agent("agent_02", 1, 0))

    assert dict(state.resources) == {Position(1, 1): Resource(ResourceType.SUPPLY, 1)}
    assert [a.agent_id for a in state.agents] == ["agent_01"]


def test_grid_tiles_are_copied_to_tuples() -> None:
    """list로 만든 격자도 tuple로 복사되어 바깥 list를 바꿔도 격자는 그대로다."""
    rows = [[E, W], [E, E]]
    grid = GridMap(2, 2, rows)  # type: ignore[arg-type]

    rows[0][0] = W

    assert grid.tiles == ((E, W), (E, E))
    assert isinstance(grid.tiles, tuple)
    assert all(isinstance(row, tuple) for row in grid.tiles)


# 모델 계약 --------------------------------------------------------------------


def test_create_orders_agents_by_id_and_resources_by_yx() -> None:
    """입력 순서와 무관하게 Agent는 id 순, 자원은 (y, x) 순이다(DD-14)."""
    state = WorldState.create(
        3,
        [make_agent("agent_03", 2, 1), make_agent("agent_01", 0, 0), make_agent("agent_02", 1, 0)],
        {
            Position(0, 2): Resource(ResourceType.LOOT, 1),
            Position(2, 0): Resource(ResourceType.SUPPLY, 1),
            Position(1, 0): Resource(ResourceType.LOOT, 2),
        },
    )

    assert [a.agent_id for a in state.agents] == ["agent_01", "agent_02", "agent_03"]
    assert list(state.resources) == [Position(1, 0), Position(2, 0), Position(0, 2)]
    assert isinstance(state.agents, tuple)


def test_states_from_differently_ordered_inputs_are_equal() -> None:
    a1, a2 = make_agent("agent_01", 0, 0), make_agent("agent_02", 1, 0)
    r1 = (Position(0, 1), Resource(ResourceType.LOOT, 1))
    r2 = (Position(1, 0), Resource(ResourceType.SUPPLY, 1))

    assert WorldState.create(0, [a1, a2], dict([r1, r2])) == WorldState.create(
        0, [a2, a1], dict([r2, r1])
    )


def test_agent_lookup_and_active_ids() -> None:
    state = WorldState.create(
        5,
        [
            make_agent("agent_02", 1, 0, AgentStatus.EXTRACTED),
            make_agent("agent_03", 2, 1),
            make_agent("agent_01", 0, 0),
            make_agent("agent_04", 0, 1, AgentStatus.EXHAUSTED),
        ],
        {},
    )

    assert state.agent("agent_03").position == Position(2, 1)
    assert state.active_ids() == ("agent_01", "agent_03")
    with pytest.raises(KeyError):
        state.agent("agent_99")


@pytest.mark.parametrize(
    ("tick", "agents", "resources"),
    [
        (-1, [], {}),
        (0, [make_agent("agent_01", 0, 0), make_agent("agent_01", 1, 0)], {}),
        (0, [], {Position(0, 0): Resource(ResourceType.LOOT, 0)}),
    ],
    ids=["negative-tick", "duplicate-agent", "empty-stack"],
)
def test_create_rejects_invalid_state(
    tick: int, agents: list[AgentState], resources: dict[Position, Resource]
) -> None:
    with pytest.raises(ValueError):
        WorldState.create(tick, agents, resources)


def test_grid_bounds_and_tile_lookup() -> None:
    grid = make_grid()

    assert grid.tile_at(Position(2, 0)) is X
    assert grid.tile_at(Position(1, 0)) is W
    assert grid.in_bounds(Position(0, 0))
    assert grid.in_bounds(Position(2, 1))
    for outside in [Position(-1, 0), Position(0, -1), Position(3, 0), Position(0, 2)]:
        assert not grid.in_bounds(outside)
        # 음수 인덱스가 반대편 칸을 읽으면 안 된다.
        with pytest.raises(IndexError):
            grid.tile_at(outside)


@pytest.mark.parametrize(
    ("width", "height", "tiles", "error"),
    [
        (2, 2, ((E, E),), ValueError),
        (2, 1, ((E, E, E),), ValueError),
        (0, 0, (), ValueError),
        (1, 1, (("EMPTY",),), TypeError),
    ],
    ids=["missing-row", "long-row", "empty", "not-tiletype"],
)
def test_grid_rejects_malformed_tiles(
    width: int, height: int, tiles: tuple[tuple[TileType, ...], ...], error: type[Exception]
) -> None:
    with pytest.raises(error):
        GridMap(width, height, tiles)


def test_spec_sorts_agent_ids_and_rejects_duplicates() -> None:
    spec = WorldSpec(make_grid(), make_rules(), ("agent_02", "agent_01"), 0)

    assert spec.agent_ids == ("agent_01", "agent_02")
    with pytest.raises(ValueError):
        WorldSpec(make_grid(), make_rules(), ("agent_01", "agent_01"), 0)


def test_spec_rejects_bad_agent_ids_type() -> None:
    """문자열 하나를 넘기면 글자 단위 id가 되지 않고 TypeError다."""
    with pytest.raises(TypeError):
        WorldSpec(make_grid(), make_rules(), "agent_01", 0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        WorldSpec(make_grid(), make_rules(), ("agent_01", 2), 0)  # type: ignore[arg-type]


@pytest.mark.parametrize("seed", [-1, 1 << 63, True])
def test_spec_rejects_out_of_range_collision_seed(seed: int) -> None:
    """collision_seed는 derive_seed의 root가 되므로 생성 시점에 범위를 확인한다."""
    with pytest.raises(ValueError):
        WorldSpec(make_grid(), make_rules(), ("agent_01",), seed)


def test_yx_key_orders_rows_first() -> None:
    """Position은 tuple이라 기본 정렬이 (x, y)다. 칸 순서(DD-14)는 yx_key로 정렬한다."""
    cells = [Position(2, 0), Position(0, 1), Position(1, 0)]

    assert sorted(cells, key=yx_key) == [Position(1, 0), Position(2, 0), Position(0, 1)]
    assert sorted(cells) == [Position(0, 1), Position(1, 0), Position(2, 0)]


def test_state_survives_pickle_and_deepcopy() -> None:
    state = WorldState.create(
        2,
        [make_agent("agent_02", 1, 0), make_agent("agent_01", 0, 0)],
        {Position(1, 1): Resource(ResourceType.SUPPLY, 2)},
    )

    for clone in (pickle.loads(pickle.dumps(state)), copy.deepcopy(state)):
        assert clone == state
        assert clone is not state
        with pytest.raises(TypeError):
            clone.resources[Position(0, 0)] = Resource(ResourceType.LOOT, 1)  # type: ignore[index]


def test_agent_state_has_no_policy_id() -> None:
    """DD-18: 코어 상태는 정책을 모른다."""
    names = {f.name for f in dataclasses.fields(AgentState)}

    assert names == {"agent_id", "position", "energy", "inventory", "status"}
