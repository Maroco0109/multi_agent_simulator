"""F04 관측과 정보 격리 인수 테스트 (T-F04-01 ~ T-F04-10)."""

import copy
import dataclasses
import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

from mas_sandbox.core.actions import (
    CANDIDATE_ACTIONS,
    Action,
    LocalView,
    Outcome,
    precondition_failure,
)
from mas_sandbox.core.canonical import canonical_json, state_checksum, static_hash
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
from mas_sandbox.core.observation import (
    AgentView,
    Observation,
    PublicRules,
    ResourceView,
    SelfView,
    TileView,
    build_all,
    build_observation,
    public_rules_from,
)
from mas_sandbox.core.resolver import WorldView, resolve
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

N, E, S, W = Direction.N, Direction.E, Direction.S, Direction.W
TILES = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}
CONFIG = Path(__file__).resolve().parents[2] / "configs" / "resource_race.toml"
COLLISION_SEED = 918273645546372819  # 관측 JSON에 이 숫자가 나오면 시드가 샌 것이다


def make_grid(rows: Sequence[str]) -> GridMap:
    tiles = tuple(tuple(TILES[c] for c in row) for row in rows)
    return GridMap(len(rows[0]), len(rows), tiles)


def open_rows(width: int, height: int, exits: Iterable[Position] = ()) -> list[str]:
    rows = [["."] * width for _ in range(height)]
    for p in exits:
        rows[p.y][p.x] = "X"
    return ["".join(row) for row in rows]


def make_spec(rows: Sequence[str], agent_ids: Iterable[str], vision_radius: int = 3) -> WorldSpec:
    rules = Rules(
        max_ticks=200,
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=vision_radius,
    )
    return WorldSpec(make_grid(rows), rules, tuple(agent_ids), collision_seed=COLLISION_SEED)


def agent(
    agent_id: str,
    x: int,
    y: int,
    *,
    energy: int = 50,
    inventory: int = 0,
    status: AgentStatus = AgentStatus.ACTIVE,
) -> AgentState:
    return AgentState(agent_id, Position(x, y), energy, inventory, status)


def world(
    agents: Sequence[AgentState],
    resources: Mapping[Position, Resource] | None = None,
    rows: Sequence[str] | None = None,
    *,
    tick: int = 0,
    vision_radius: int = 3,
) -> tuple[WorldSpec, WorldState, PublicRules]:
    spec = make_spec(rows or open_rows(20, 20), (a.agent_id for a in agents), vision_radius)
    state = WorldState.create(tick, agents, resources or {})
    return spec, state, public_rules_from(spec, score_loot=10, score_extraction=20)


def observe(
    agents: Sequence[AgentState],
    resources: Mapping[Position, Resource] | None = None,
    rows: Sequence[str] | None = None,
    *,
    who: str = "me",
    vision_radius: int = 3,
) -> Observation:
    spec, state, rules = world(agents, resources, rows, vision_radius=vision_radius)
    return build_observation(spec, state, who, rules)


def manhattan(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


def yx(p: Position) -> tuple[int, int]:
    return (p.y, p.x)


# T-F04-01 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("x", "y", "count"),
    [(10, 10, 25), (0, 0, 10), (0, 10, 16), (19, 19, 10), (10, 0, 16)],
)
def test_visible_tile_count(x: int, y: int, count: int) -> None:
    """T-F04-01: radius 3, 20×20. `(10,10)` 25칸, `(0,0)` 10칸, `(0,10)` 16칸(반대 모서리도)."""
    obs = observe([agent("me", x, y)])
    me = Position(x, y)
    positions = [t.position for t in obs.visible_tiles]

    assert len(positions) == count
    assert positions == sorted(positions, key=yx)  # (y, x) 순
    assert len(set(positions)) == count
    assert all(manhattan(p, me) <= 3 and 0 <= p.x < 20 and 0 <= p.y < 20 for p in positions)
    expected = {
        Position(px, py)
        for py in range(20)
        for px in range(20)
        if manhattan(Position(px, py), me) <= 3
    }
    assert set(positions) == expected


def test_visible_tiles_report_tile_type() -> None:
    rows = open_rows(20, 20, exits=[Position(11, 10)])
    rows[9] = rows[9][:10] + "#" + rows[9][11:]  # (10, 9) 벽
    obs = observe([agent("me", 10, 10)], rows=rows)
    tiles = {t.position: t.tile for t in obs.visible_tiles}

    assert tiles[Position(10, 9)] is TileType.WALL
    assert tiles[Position(11, 10)] is TileType.EXIT
    assert tiles[Position(10, 10)] is TileType.EMPTY


# T-F04-02 ---------------------------------------------------------------------


def test_resources_within_radius_only() -> None:
    """T-F04-02: 거리 3 자원은 보이고 거리 4는 안 보인다. 보이는 자원은 (position, type, amount)."""
    resources = {
        Position(13, 10): Resource(ResourceType.SUPPLY, 2),  # 거리 3
        Position(10, 7): Resource(ResourceType.LOOT, 5),  # 거리 3
        Position(11, 11): Resource(ResourceType.LOOT, 1),  # 거리 2
        Position(14, 10): Resource(ResourceType.SUPPLY, 7),  # 거리 4
        Position(8, 12): Resource(ResourceType.LOOT, 9),  # 거리 4
    }
    obs = observe([agent("me", 10, 10)], resources)

    assert obs.visible_resources == (
        ResourceView(Position(10, 7), ResourceType.LOOT, 5),
        ResourceView(Position(13, 10), ResourceType.SUPPLY, 2),
        ResourceView(Position(11, 11), ResourceType.LOOT, 1),
    )


# T-F04-03 ---------------------------------------------------------------------


def test_agents_within_radius_only_id_and_position() -> None:
    """T-F04-03: 거리 3 ACTIVE Agent는 id·위치만. 거리 4, 비활성 Agent, 자기 자신은 없다."""
    obs = observe(
        [
            agent("me", 10, 10),
            agent("near", 12, 11, energy=73, inventory=11),  # 거리 3
            agent("touch", 10, 9),  # 거리 1
            agent("far", 14, 10),  # 거리 4
            agent("gone", 9, 10, status=AgentStatus.EXTRACTED),
            agent("dead", 10, 11, status=AgentStatus.EXHAUSTED),
            agent("late", 11, 10, status=AgentStatus.TIMED_OUT),
        ]
    )

    assert obs.visible_agents == (
        AgentView("touch", Position(10, 9)),
        AgentView("near", Position(12, 11)),
    )
    assert [f.name for f in dataclasses.fields(AgentView)] == ["agent_id", "position"]


def test_inactive_agent_cell_is_free_in_observation() -> None:
    """비활성 Agent가 남은 칸은 관측에서도 점유가 아니다(DD-04). 그쪽 이동이 legal이다."""
    obs = observe(
        [agent("me", 10, 10), agent("gone", 11, 10, status=AgentStatus.EXTRACTED)],
    )

    assert obs.is_occupied(Position(11, 10)) is False
    assert Action.move(E) in obs.legal_actions


# T-F04-04 ---------------------------------------------------------------------

PUBLIC_RULE_KEYS = (
    "width",
    "height",
    "max_ticks",
    "max_energy",
    "energy_per_tick",
    "supply_gain",
    "vision_radius",
    "n_agents",
    "score_loot",
    "score_extraction",
)
# 키를 경로째 고정한다. `energy`는 `self_state`에서는 허용되지만 `visible_agents[]`에 나오면
# 누출이다.
ALLOWED_PATHS = {
    "tick",
    "self_state",
    "self_state.agent_id",
    "self_state.position",
    "self_state.energy",
    "self_state.inventory",
    "visible_tiles",
    "visible_tiles[].position",
    "visible_tiles[].tile",
    "visible_resources",
    "visible_resources[].position",
    "visible_resources[].type",
    "visible_resources[].amount",
    "visible_agents",
    "visible_agents[].agent_id",
    "visible_agents[].position",
    "legal_actions",
    "legal_actions[].type",
    "legal_actions[].direction",
    "public_rules",
    *(f"public_rules.{key}" for key in PUBLIC_RULE_KEYS),
}


def key_paths(value: object, prefix: str = "") -> set[str]:
    """dict 키를 경로로 모은다. list 원소는 `[]`로 적는다(예: `visible_agents[].agent_id`)."""
    paths: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths |= {path} | key_paths(item, path)
    elif isinstance(value, list):
        for item in value:
            paths |= key_paths(item, prefix + "[]")
    return paths


def crowded_case() -> Observation:
    """시야 안에 자원·탈출구·다른 Agent(활성·비활성)가 모두 있어 모든 키가 나오는 관측."""
    rows = open_rows(20, 20, exits=[Position(10, 10)])
    return observe(
        [
            agent("me", 10, 10, energy=64, inventory=2),
            agent("rival", 11, 10, energy=73, inventory=11),
            agent("ghost", 9, 10, energy=37, inventory=13, status=AgentStatus.EXHAUSTED),
        ],
        {
            Position(10, 9): Resource(ResourceType.SUPPLY, 3),
            Position(17, 17): Resource(ResourceType.LOOT, 42),
        },
        rows,
    )


def test_to_dict_keys_are_exactly_the_allowed_set() -> None:
    """T-F04-04: `to_dict()`의 키를 재귀로 모은 집합이 허용 목록과 정확히 같다(경로까지)."""
    data = crowded_case().to_dict()

    assert key_paths(data) == ALLOWED_PATHS


def test_to_dict_has_no_hidden_values() -> None:
    """T-F04-04: 시드, 다른 Agent의 energy·inventory·status, 정책 정보가 없다."""
    obs = crowded_case()
    data = obs.to_dict()
    text = canonical_json(data)

    assert str(COLLISION_SEED) not in text
    names = {path.rsplit(".", 1)[-1] for path in key_paths(data)}
    assert names.isdisjoint({"seed", "collision_seed", "status", "policy", "policy_id"})
    for status in AgentStatus:
        assert status.name not in text
    visible_agents = data["visible_agents"]
    assert visible_agents == [{"agent_id": "rival", "position": [11, 10]}]
    self_state = data["self_state"]
    assert isinstance(self_state, dict)
    assert (self_state["energy"], self_state["inventory"]) == (64, 2)
    assert "ghost" not in text
    assert "[17,17]" not in text  # 시야 밖 자원


def test_dataclass_fields_match_dict_keys() -> None:
    """정책이 속성으로 읽을 수 있는 정보도 `to_dict()`와 같은 허용 목록 안에 있다.

    필드를 하나 더하면(예: `world_seed`) `to_dict()`에 안 넣어도 정책은 읽을 수 있으므로,
    필드 이름 자체를 고정한다.
    """
    data = crowded_case().to_dict()
    sections: dict[type, set[str]] = {
        Observation: {
            "tick",
            "self_state",
            "visible_tiles",
            "visible_resources",
            "visible_agents",
            "legal_actions",
            "public_rules",
        },
        SelfView: {"agent_id", "position", "energy", "inventory"},
        TileView: {"position", "tile"},
        ResourceView: {"position", "type", "amount"},
        AgentView: {"agent_id", "position"},
        PublicRules: set(PUBLIC_RULE_KEYS),
    }
    for cls, keys in sections.items():
        assert {f.name for f in dataclasses.fields(cls)} == keys, cls.__name__
    assert set(data) == sections[Observation]
    public = data["public_rules"]
    assert isinstance(public, dict)
    assert set(public) == sections[PublicRules]


def test_to_dict_example() -> None:
    """작은 사례의 `to_dict()` 전체. 좌표는 `[x, y]`, Enum은 이름, 목록은 `(y, x)` 순이다."""
    rows = ["...", "#.X", "..."]
    obs = observe(
        [
            agent("me", 1, 1, energy=40, inventory=1),
            agent("b", 1, 2, energy=90),
            agent("c", 0, 0),  # 거리 2, 안 보임
        ],
        {
            Position(1, 1): Resource(ResourceType.LOOT, 2),
            Position(2, 2): Resource(ResourceType.SUPPLY, 1),  # 거리 2, 안 보임
        },
        rows,
        vision_radius=1,
    )

    expected = {
        "tick": 1,
        "self_state": {"agent_id": "me", "position": [1, 1], "energy": 40, "inventory": 1},
        "visible_tiles": [
            {"position": [1, 0], "tile": "EMPTY"},
            {"position": [0, 1], "tile": "WALL"},
            {"position": [1, 1], "tile": "EMPTY"},
            {"position": [2, 1], "tile": "EXIT"},
            {"position": [1, 2], "tile": "EMPTY"},
        ],
        "visible_resources": [{"position": [1, 1], "type": "LOOT", "amount": 2}],
        "visible_agents": [{"agent_id": "b", "position": [1, 2]}],
        "legal_actions": [
            {"type": "MOVE", "direction": "N"},
            {"type": "MOVE", "direction": "E"},
            {"type": "COLLECT"},
            {"type": "WAIT"},
        ],
        "public_rules": {
            "width": 3,
            "height": 3,
            "max_ticks": 200,
            "max_energy": 100,
            "energy_per_tick": 1,
            "supply_gain": 20,
            "vision_radius": 1,
            "n_agents": 3,
            "score_loot": 10,
            "score_extraction": 20,
        },
    }
    assert obs.to_dict() == expected
    assert json.loads(canonical_json(obs.to_dict())) == expected  # JSON 왕복


# T-F04-05 ---------------------------------------------------------------------

IMMUTABLE_LEAVES = (int, str, Enum, type(None))


def reachable(obj: object) -> Iterator[object]:
    """`obj`에서 dataclass 필드와 tuple 원소를 따라 닿는 모든 객체(Enum 내부는 들어가지 않는다)."""
    yield obj
    if isinstance(obj, IMMUTABLE_LEAVES):
        return
    if isinstance(obj, tuple):
        for item in obj:
            yield from reachable(item)
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for f in dataclasses.fields(obj):
            yield from reachable(getattr(obj, f.name))


def is_immutable(obj: object) -> bool:
    if isinstance(obj, (*IMMUTABLE_LEAVES, tuple)):
        return True
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        frozen: bool = obj.__dataclass_params__.frozen  # type: ignore[attr-defined]
        # 필드 밖에 숨겨 둔 속성(캐시 dict 등)이 없어야 한다.
        hidden = set(vars(obj)) - {f.name for f in dataclasses.fields(obj)}
        return frozen and not hidden
    return False


def test_observation_is_frozen() -> None:
    """T-F04-05: 필드 대입 시 `FrozenInstanceError`."""
    obs = crowded_case()

    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.tick = 99  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.self_state.energy = 100  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.visible_tiles[0].tile = TileType.EXIT  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.visible_resources[0].amount = 99  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.visible_agents[0].position = Position(0, 0)  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.public_rules.vision_radius = 20  # type: ignore[misc]
    with pytest.raises(TypeError):
        obs.legal_actions[0] = Action.wait()  # type: ignore[index]


def test_observation_holds_only_immutable_objects() -> None:
    """T-F04-05: 관측에서 닿는 모든 객체가 불변이고, 월드 객체를 참조하지 않는다."""
    obs = crowded_case()
    objects = list(reachable(obs))

    assert [o for o in objects if not is_immutable(o)] == []
    assert not any(isinstance(o, (WorldState, WorldSpec, GridMap, AgentState)) for o in objects)


def test_two_observations_share_only_immutable_objects() -> None:
    """T-F04-05: 두 Agent의 관측이 공유하는 객체는 불변 객체뿐이다."""
    spec, state, rules = world(
        [agent("a", 10, 10), agent("b", 11, 10)],
        {Position(10, 11): Resource(ResourceType.LOOT, 1)},
    )
    observations = build_all(spec, state, rules)
    ids_a = {id(o): o for o in reachable(observations["a"])}
    ids_b = {id(o): o for o in reachable(observations["b"])}
    shared = [ids_a[i] for i in ids_a.keys() & ids_b.keys()]

    assert shared  # PublicRules·Action 등은 실제로 공유된다
    assert all(is_immutable(o) for o in shared)


def test_observation_unchanged_after_world_advances() -> None:
    """T-F04-05: 관측을 만든 뒤 다음 상태로 진행해도 관측 내용은 그대로다."""
    spec, state, rules = world(
        [agent("a", 10, 10), agent("b", 12, 10)],
        {Position(10, 11): Resource(ResourceType.LOOT, 1)},
    )
    obs = build_observation(spec, state, "a", rules)
    before = obs.to_dict()

    # F05 엔진이 아직 없어 다음 상태를 손으로 만든다: 둘 다 이동 성공, 에너지 1 소모,
    # 자원은 사라진 것으로 둔다. 관측에는 원래 자원이 그대로 남아 있어야 한다.
    result = resolve(spec, state, {"a": Action.move(S), "b": Action.move(W)}, priority=["a", "b"])
    assert {r.outcome for r in result.values()} == {Outcome.SUCCESS}
    next_state = WorldState.create(
        state.tick + 1, [agent("a", 10, 11, energy=49), agent("b", 11, 10, energy=49)], {}
    )
    build_all(spec, next_state, rules)

    assert next_state.agent("a").position == Position(10, 11)
    assert obs.to_dict() == before
    assert obs.self_state.position == Position(10, 10)
    assert obs.visible_resources == (ResourceView(Position(10, 11), ResourceType.LOOT, 1),)


def test_changing_to_dict_output_affects_nothing() -> None:
    """PLAN §14.1: 관측에서 꺼낸 값을 바꿔도 관측과 원본 상태는 그대로다."""
    spec, state, rules = world(
        [agent("a", 10, 10), agent("b", 11, 10)],
        {Position(10, 11): Resource(ResourceType.LOOT, 1)},
    )
    checksum = state_checksum(static_hash(spec), state)
    obs = build_observation(spec, state, "a", rules)
    before = obs.to_dict()

    data = obs.to_dict()
    self_state = data["self_state"]
    assert isinstance(self_state, dict)
    self_state["energy"] = 999
    position = self_state["position"]
    assert isinstance(position, list)
    position[0] = 0
    for key in ("visible_tiles", "visible_resources", "visible_agents", "legal_actions"):
        items = data[key]
        assert isinstance(items, list)
        items.clear()

    assert obs.to_dict() == before
    assert state_checksum(static_hash(spec), state) == checksum
    assert state.agent("a") == agent("a", 10, 10)


# T-F04-06 ---------------------------------------------------------------------


def test_legal_order_on_exit() -> None:
    """T-F04-06: 탈출구 위, 사방이 빈 칸 → `MOVE N, MOVE E, MOVE S, MOVE W, EXTRACT, WAIT`."""
    obs = observe([agent("me", 10, 10)], rows=open_rows(20, 20, exits=[Position(10, 10)]))

    assert obs.legal_actions == (
        Action.move(N),
        Action.move(E),
        Action.move(S),
        Action.move(W),
        Action.extract(),
        Action.wait(),
    )


def test_legal_excludes_static_failures() -> None:
    """맵 밖·벽·점유 칸 이동, 자원 없는 COLLECT, 탈출구 밖 EXTRACT는 빠진다."""
    rows = open_rows(5, 5)
    rows[1] = "#...."  # (0, 1) 벽
    obs = observe([agent("me", 0, 0), agent("b", 1, 0)], rows=rows)

    assert obs.legal_actions == (Action.wait(),)


@pytest.mark.parametrize(
    ("resource_type", "energy", "collect_is_legal"),
    [
        (ResourceType.SUPPLY, 100, False),  # SUPPLY_FULL
        (ResourceType.SUPPLY, 99, True),
        (ResourceType.LOOT, 100, True),
    ],
)
def test_legal_collect(resource_type: ResourceType, energy: int, collect_is_legal: bool) -> None:
    obs = observe(
        [agent("me", 10, 10, energy=energy)],
        {Position(10, 10): Resource(resource_type, 1)},
    )

    assert (Action.collect() in obs.legal_actions) is collect_is_legal


# T-F04-07 ---------------------------------------------------------------------

INACTIVE = (AgentStatus.EXHAUSTED, AgentStatus.EXTRACTED, AgentStatus.TIMED_OUT)


def random_world(rng: DeterministicRng) -> tuple[WorldSpec, WorldState, PublicRules]:
    """무작위 격자(3~8 × 3~8, 벽 20%·탈출구 10%), Agent 1~6명(ACTIVE 75%), 반경 1~3."""
    while True:
        width, height = 3 + rng.randbelow(6), 3 + rng.randbelow(6)
        rows = ["".join(rng.choice("##X.......") for _ in range(width)) for _ in range(height)]
        cells = [Position(x, y) for y in range(height) for x in range(width) if rows[y][x] != "#"]
        if cells:
            break
    n_agents = 1 + rng.randbelow(min(6, len(cells)))
    agents = [
        agent(
            f"agent_{i}",
            cell.x,
            cell.y,
            energy=rng.choice((1, 50, 99, 100)),
            inventory=rng.randbelow(4),
            status=AgentStatus.ACTIVE if rng.randbelow(4) else rng.choice(INACTIVE),
        )
        for i, cell in enumerate(rng.shuffle(cells)[:n_agents])
    ]
    resources = {
        cell: Resource(rng.choice(tuple(ResourceType)), 1 + rng.randbelow(3))
        for cell in cells
        if rng.randbelow(3) == 0
    }
    spec = make_spec(rows, (a.agent_id for a in agents), vision_radius=1 + rng.randbelow(3))
    state = WorldState.create(rng.randbelow(10), agents, resources)
    return spec, state, public_rules_from(spec, score_loot=10, score_extraction=20)


def test_legal_actions_match_world_preconditions() -> None:
    """T-F04-07: 무작위 상태 200개 × Agent × 후보 7개에서 legal ⇔ `precondition_failure(WorldView)`.

    관측 뷰(시야 제한)와 월드 뷰(전체 상태)가 같은 판정을 내는지 본다. 반경 1에서도 같아야
    한다(DD-09). 덧붙여 DD-09의 보장 — legal 행동은 SUCCESS·COLLISION_LOST로만, 나머지는
    Invalid로 끝남 — 을 `resolve()`로 확인한다.
    """
    rng = DeterministicRng(20261216)
    failures: Counter[Outcome | None] = Counter()
    radius_one_checks = 0
    resolved: Counter[tuple[bool, Outcome]] = Counter()

    for _ in range(200):
        spec, state, rules = random_world(rng)
        observations = build_all(spec, state, rules)
        assert list(observations) == list(state.active_ids())
        for agent_id, obs in observations.items():
            world_view = WorldView(spec, state, agent_id)
            for action in CANDIDATE_ACTIONS:
                failure = precondition_failure(world_view, action)
                failures[failure] += 1
                assert (action in obs.legal_actions) == (failure is None), (agent_id, action)
                radius_one_checks += spec.rules.vision_radius == 1
            # 순서는 후보 순서(DD-09) 그대로다.
            assert obs.legal_actions == tuple(
                a for a in CANDIDATE_ACTIONS if a in obs.legal_actions
            )

        actions = {agent_id: rng.choice(CANDIDATE_ACTIONS) for agent_id in observations}
        result = resolve(spec, state, actions, priority=rng.shuffle(spec.agent_ids))
        for agent_id, resolution in result.items():
            is_legal = actions[agent_id] in observations[agent_id].legal_actions
            resolved[(is_legal, resolution.outcome)] += 1
            if is_legal:
                assert resolution.outcome in (Outcome.SUCCESS, Outcome.COLLISION_LOST)
            else:
                assert resolution.outcome not in (Outcome.SUCCESS, Outcome.COLLISION_LOST)

    # 빈 통과가 아닌지: 모든 정적 실패 이유와 통과가 실제로 나왔고, 반경 1 사례가 있다.
    invalid = set(Outcome) - {Outcome.SUCCESS, Outcome.COLLISION_LOST}
    assert set(failures) == invalid | {None}, failures
    assert min(failures.values()) >= 10, failures
    assert radius_one_checks >= 300
    assert resolved[(True, Outcome.SUCCESS)] > 0
    assert sum(n for (legal, _), n in resolved.items() if not legal) > 0


# T-F04-08 ---------------------------------------------------------------------


def test_build_all_uses_one_snapshot() -> None:
    """T-F04-08: 모든 관측의 `tick`이 `state.tick + 1`이고, 다른 Agent 위치가 `state`와 같다."""
    spec, state, rules = world(
        [
            agent("a", 10, 10),
            agent("b", 11, 10),
            agent("c", 10, 12),
            agent("d", 9, 9, status=AgentStatus.EXHAUSTED),
        ],
        tick=7,
    )
    observations = build_all(spec, state, rules)

    assert list(observations) == ["a", "b", "c"]
    positions = {a.agent_id: a.position for a in state.agents if a.status is AgentStatus.ACTIVE}
    for agent_id, obs in observations.items():
        assert obs.tick == 8
        assert obs.self_state.position == positions[agent_id]
        seen = {view.agent_id: view.position for view in obs.visible_agents}
        assert seen == {i: p for i, p in positions.items() if i != agent_id}  # 서로 다 보인다


def test_build_all_without_active_agents() -> None:
    spec, state, rules = world([agent("a", 1, 1, status=AgentStatus.EXTRACTED)])

    assert build_all(spec, state, rules) == {}


# T-F04-09 ---------------------------------------------------------------------


def test_observation_is_pure_function() -> None:
    """T-F04-09: 같은 `(spec, state, agent_id, public_rules)`로 두 번 만든 관측이 같다."""
    spec, state, rules = world(
        [agent("a", 10, 10), agent("b", 11, 10), agent("c", 18, 18)],
        {Position(10, 11): Resource(ResourceType.LOOT, 1)},
    )
    first = build_observation(spec, state, "a", rules)
    second = build_observation(spec, state, "a", rules)
    copied = build_observation(copy.deepcopy(spec), copy.deepcopy(state), "a", rules)

    assert first.to_dict() == second.to_dict() == copied.to_dict()
    assert first == second == copied


# T-F04-10 ---------------------------------------------------------------------


@pytest.mark.parametrize(("x", "visible"), [(13, True), (14, False)])
def test_exit_seen_only_within_radius(x: int, visible: bool) -> None:
    """T-F04-10: 탈출구가 거리 3이면 `visible_tiles`에 EXIT가 있고, 거리 4면 없다."""
    obs = observe([agent("me", 10, 10)], rows=open_rows(20, 20, exits=[Position(x, 10)]))
    exits = [t.position for t in obs.visible_tiles if t.tile is TileType.EXIT]

    assert exits == ([Position(x, 10)] if visible else [])


# public_rules ------------------------------------------------------------------


def test_public_rules_from_spec() -> None:
    spec = make_spec(open_rows(7, 5), ["a", "b"], vision_radius=2)

    assert public_rules_from(spec, score_loot=3, score_extraction=4) == PublicRules(
        width=7,
        height=5,
        max_ticks=200,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=2,
        n_agents=2,
        score_loot=3,
        score_extraction=4,
    )


def test_public_rules_must_match_spec() -> None:
    """`spec`과 다른 규칙을 넘기면 정책이 틀린 사전 지식을 받으므로 거절한다."""
    spec, state, rules = world([agent("a", 1, 1)])

    with pytest.raises(ValueError, match="public_rules"):
        build_observation(spec, state, "a", dataclasses.replace(rules, max_ticks=50))
    with pytest.raises(ValueError, match="public_rules"):
        build_observation(spec, state, "a", dataclasses.replace(rules, n_agents=2))


def test_build_observation_rejects_bad_requests() -> None:
    spec, state, rules = world([agent("a", 1, 1), agent("z", 3, 3, status=AgentStatus.EXHAUSTED)])

    with pytest.raises(KeyError):
        build_observation(spec, state, "nobody", rules)
    with pytest.raises(ValueError, match="ACTIVE"):
        build_observation(spec, state, "z", rules)

    blind, blind_state, blind_rules = world([agent("a", 1, 1)], vision_radius=0)
    with pytest.raises(ValueError, match="vision_radius"):
        build_observation(blind, blind_state, "a", blind_rules)


def test_score_weights_reach_observation() -> None:
    config = load_scenario_config(CONFIG, {"score.loot": 7, "score.extraction": 0})
    spec, state = generate_world(config, 42)
    rules = public_rules_from(spec, config.score.loot, config.score.extraction)
    obs = build_observation(spec, state, "agent_01", rules)

    assert (obs.public_rules.score_loot, obs.public_rules.score_extraction) == (7, 0)


# LocalView ---------------------------------------------------------------------


def test_observation_local_view_answers_only_visible_cells() -> None:
    obs = observe(
        [agent("me", 10, 10, energy=61), agent("b", 11, 10)],
        {Position(10, 9): Resource(ResourceType.SUPPLY, 2)},
    )
    view: LocalView = obs
    far = Position(15, 15)
    methods: tuple[Callable[[Position], object], ...] = (
        view.tile_at,
        view.resource_at,
        view.is_occupied,
    )

    assert view.self_position() == Position(10, 10)
    assert view.self_energy() == 61
    assert view.max_energy() == 100
    assert view.in_bounds(far) and not view.in_bounds(Position(20, 0))
    assert view.tile_at(Position(13, 10)) is TileType.EMPTY
    assert view.resource_at(Position(10, 9)) == Resource(ResourceType.SUPPLY, 2)
    assert view.resource_at(Position(10, 10)) is None
    assert view.is_occupied(Position(11, 10)) is True
    assert view.is_occupied(Position(10, 10)) is False  # 자기 자리
    for method in methods:
        with pytest.raises(KeyError):
            method(far)
        with pytest.raises(KeyError):
            method(Position(-1, 10))


def test_hand_built_observation_is_normalized() -> None:
    """손으로 만든 관측도 목록을 tuple로 바꿔 `(y, x)` 순으로 정렬하고 legal_actions를 계산한다.

    3×3, 반경 1, 나는 `(1,1)` LOOT 위. 북쪽 `(1,0)`과 남쪽 `(1,2)`에 Agent, 서쪽 `(0,1)` 벽,
    동쪽 `(2,1)` 탈출구 → `MOVE E, COLLECT, WAIT`.
    """
    p = Position
    lists: dict[str, Any] = {  # 타입 힌트는 tuple이지만 list가 들어와도 정규화한다
        "visible_tiles": [
            TileView(p(1, 2), TileType.EMPTY),
            TileView(p(2, 1), TileType.EXIT),
            TileView(p(1, 1), TileType.EMPTY),
            TileView(p(0, 1), TileType.WALL),
            TileView(p(1, 0), TileType.EMPTY),
        ],
        "visible_resources": [
            ResourceView(p(2, 1), ResourceType.SUPPLY, 1),
            ResourceView(p(1, 1), ResourceType.LOOT, 1),
        ],
        "visible_agents": [AgentView("z", p(1, 2)), AgentView("y", p(1, 0))],
    }
    rules = PublicRules(3, 3, 10, 100, 1, 20, 1, 3, 10, 20)
    obs = Observation(
        tick=1, self_state=SelfView("me", p(1, 1), 50, 0), public_rules=rules, **lists
    )

    assert [t.position for t in obs.visible_tiles] == [p(1, 0), p(0, 1), p(1, 1), p(2, 1), p(1, 2)]
    assert [r.position for r in obs.visible_resources] == [p(1, 1), p(2, 1)]
    assert [a.agent_id for a in obs.visible_agents] == ["y", "z"]
    assert obs.legal_actions == (Action.move(E), Action.collect(), Action.wait())


def test_legal_actions_cannot_be_supplied() -> None:
    """legal_actions는 생성자 인자가 아니다. 자기 칸 정보와 어긋난 legal_actions를 넣을 수 없다."""
    obs = crowded_case()
    fields: dict[str, Any] = {
        f.name: getattr(obs, f.name) for f in dataclasses.fields(obs) if f.name != "legal_actions"
    }

    with pytest.raises(TypeError):
        Observation(**fields, legal_actions=(Action.move(N),))  # type: ignore[call-arg]
    assert Observation(**fields) == obs
    assert dataclasses.replace(obs, tick=obs.tick) == obs


def test_hand_built_observation_needs_adjacent_tiles() -> None:
    """인접 칸이 빠진 관측은 legal_actions를 정할 수 없으므로 만들 때 `KeyError`다(DD-09)."""
    p = Position
    rules = PublicRules(3, 3, 10, 100, 1, 20, 1, 1, 10, 20)

    with pytest.raises(KeyError):
        Observation(
            tick=1,
            self_state=SelfView("me", p(1, 1), 50, 0),
            visible_tiles=(TileView(p(1, 1), TileType.EMPTY),),
            visible_resources=(),
            visible_agents=(),
            public_rules=rules,
        )


# resource_race ------------------------------------------------------------------


def test_resource_race_initial_observations() -> None:
    """초안 맵 시드 42의 tick 0: Agent 3명 모두 관측을 받고, 시작점이 멀어 서로 안 보인다."""
    config = load_scenario_config(CONFIG)
    spec, state = generate_world(config, 42)
    rules = public_rules_from(spec, config.score.loot, config.score.extraction)
    observations = build_all(spec, state, rules)

    assert list(observations) == ["agent_01", "agent_02", "agent_03"]
    for obs in observations.values():
        assert obs.tick == 1
        assert obs.visible_agents == ()
        assert obs.public_rules.n_agents == 3
        assert Action.wait() in obs.legal_actions
        json.loads(canonical_json(obs.to_dict()))
