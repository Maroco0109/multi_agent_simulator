"""F01 정규화·체크섬 인수 테스트 (T-F01-05)와 DD-13 형식 검사."""

import hashlib
import json

import pytest

from mas_sandbox.core.canonical import (
    canonical_json,
    state_checksum,
    state_to_canonical,
    static_hash,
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

E, W, X = TileType.EMPTY, TileType.WALL, TileType.EXIT
RULES = Rules(
    max_ticks=200,
    initial_energy=100,
    max_energy=100,
    energy_per_tick=1,
    supply_gain=20,
    vision_radius=3,
)


def make_spec(collision_seed: int = 77, rules: Rules = RULES) -> WorldSpec:
    grid = GridMap(4, 3, ((W, W, W, W), (W, E, E, X), (W, W, W, W)))
    return WorldSpec(grid, rules, ("agent_01", "agent_02"), collision_seed)


def make_state(tick: int = 4) -> WorldState:
    return WorldState.create(
        tick,
        [
            AgentState("agent_02", Position(2, 1), 61, 0, AgentStatus.EXHAUSTED),
            AgentState("agent_01", Position(1, 1), 96, 2, AgentStatus.ACTIVE),
        ],
        {
            Position(3, 1): Resource(ResourceType.LOOT, 2),
            Position(1, 1): Resource(ResourceType.SUPPLY, 1),
        },
    )


# T-F01-05 ---------------------------------------------------------------------


def test_key_insertion_order_does_not_matter() -> None:
    """T-F01-05: 키 삽입 순서만 다른 dict 두 개의 canonical_json이 같다."""
    a = {"b": 1, "a": {"y": [1, 2], "x": None}}
    b = {"a": {"x": None, "y": [1, 2]}, "b": 1}

    assert canonical_json(a) == canonical_json(b) == '{"a":{"x":null,"y":[1,2]},"b":1}'


@pytest.mark.parametrize("value", [1.0, {"energy": 0.5}, [1, 2.5], (float("nan"),)])
def test_float_is_rejected(value: object) -> None:
    """T-F01-05: float이 어디에 있어도 TypeError."""
    with pytest.raises(TypeError):
        canonical_json(value)


def test_enum_and_coordinates_serialization() -> None:
    """T-F01-05: Enum은 .name, 좌표(tuple)는 list로 쓴다."""
    obj = {"dir": Direction.E, "status": AgentStatus.TIMED_OUT, "pos": Position(3, 4), "t": (1, 2)}

    assert canonical_json(obj) == '{"dir":"E","pos":[3,4],"status":"TIMED_OUT","t":[1,2]}'


def test_output_is_ascii_without_spaces() -> None:
    assert canonical_json({"이름": "값"}) == '{"\\uc774\\ub984":"\\uac12"}'


@pytest.mark.parametrize("value", [{1: "a"}, {Position(0, 0): "a"}, {1, 2}, object()])
def test_unsupported_keys_and_types_are_rejected(value: object) -> None:
    with pytest.raises(TypeError):
        canonical_json(value)


# DD-13 상태 체크섬 --------------------------------------------------------------


def test_state_to_canonical_layout() -> None:
    """DD-13: agents는 id 순 [id, x, y, energy, inventory, status], resources는 (y, x) 순."""
    canonical = state_to_canonical("abc", make_state())

    assert canonical == {
        "static": "abc",
        "tick": 4,
        "agents": [
            ["agent_01", 1, 1, 96, 2, "ACTIVE"],
            ["agent_02", 2, 1, 61, 0, "EXHAUSTED"],
        ],
        "resources": [[1, 1, "SUPPLY", 1], [3, 1, "LOOT", 2]],
    }


def test_canonical_state_survives_json_round_trip() -> None:
    """기록(F08)에서 읽은 상태로 체크섬을 다시 계산해도 같아야 한다."""
    canonical = state_to_canonical(static_hash(make_spec()), make_state())
    reloaded = json.loads(json.dumps(canonical))

    assert reloaded == canonical
    assert canonical_json(reloaded) == canonical_json(canonical)


def test_checksum_is_sha256_of_canonical_json() -> None:
    spec_hash = static_hash(make_spec())
    state = make_state()
    expected = hashlib.sha256(
        canonical_json(state_to_canonical(spec_hash, state)).encode()
    ).hexdigest()

    assert state_checksum(spec_hash, state) == expected
    assert len(expected) == 64


def test_checksum_golden_value() -> None:
    """DD-13 형식이 바뀌면 이전 기록의 체크섬이 맞지 않으므로 처음 계산한 값을 고정한다."""
    spec_hash = static_hash(make_spec())

    assert spec_hash == "55a7f8c7424c84a1e2d3156ccbae09e631b9b53fd227ab35ecdbaf5759db26fd"
    assert (
        state_checksum(spec_hash, make_state())
        == "e94359984409efc00a50871e365cad412da06100b27dd34f1a2449e85f7e8220"
    )


def test_checksum_changes_with_state_and_static_part() -> None:
    spec_hash = static_hash(make_spec())
    base = state_checksum(spec_hash, make_state())

    assert state_checksum(spec_hash, make_state(tick=5)) != base
    assert state_checksum(static_hash(make_spec(collision_seed=78)), make_state()) != base
    moved = WorldState.create(
        4,
        [
            AgentState("agent_02", Position(2, 1), 61, 0, AgentStatus.EXHAUSTED),
            AgentState("agent_01", Position(1, 1), 95, 2, AgentStatus.ACTIVE),
        ],
        make_state().resources,
    )
    assert state_checksum(spec_hash, moved) != base


def test_static_hash_covers_grid_rules_and_collision_seed() -> None:
    base = static_hash(make_spec())
    other_rules = Rules(
        max_ticks=150,
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=3,
    )
    other_grid = WorldSpec(
        GridMap(4, 3, ((W, W, W, W), (W, E, X, E), (W, W, W, W))),
        RULES,
        ("agent_01", "agent_02"),
        77,
    )

    assert static_hash(make_spec()) == base
    assert static_hash(make_spec(rules=other_rules)) != base
    assert static_hash(make_spec(collision_seed=0)) != base
    assert static_hash(other_grid) != base
