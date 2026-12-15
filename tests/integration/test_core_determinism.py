"""F01 인수 테스트 T-F01-06: `PYTHONHASHSEED`가 다른 프로세스에서도 결과가 같다.

하위 프로세스는 Agent·자원을 일부러 `set`으로 한 번 거쳐서 넘긴다. 문자열이 든 set의 순회 순서는
`PYTHONHASHSEED`마다 달라서, 코어가 입력 순서를 그대로 쓰면 체크섬이 프로세스마다 달라진다.
"""

import json
import os
import subprocess
import sys

SCRIPT = r"""
import json

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.core.models import (
    AgentState, AgentStatus, GridMap, Position, Resource, ResourceType, Rules, TileType,
    WorldSpec, WorldState,
)
from mas_sandbox.core.rng import DeterministicRng, derive_seed

E, W, X = TileType.EMPTY, TileType.WALL, TileType.EXIT
grid = GridMap(6, 4, (
    (W, W, W, W, W, W),
    (W, E, E, E, E, W),
    (W, E, W, E, X, W),
    (W, W, W, W, W, W),
))
rules = Rules(max_ticks=200, initial_energy=100, max_energy=100, energy_per_tick=1,
              supply_gain=20, vision_radius=3)
ids = {"agent_01", "agent_02", "agent_03", "agent_04"}
spec = WorldSpec(grid, rules, tuple(ids), derive_seed(2026, "collision"))

agents = {
    AgentState("agent_01", Position(1, 1), 97, 1, AgentStatus.ACTIVE),
    AgentState("agent_02", Position(4, 1), 40, 0, AgentStatus.EXTRACTED),
    AgentState("agent_03", Position(1, 2), 12, 3, AgentStatus.ACTIVE),
    AgentState("agent_04", Position(3, 2), 0, 2, AgentStatus.EXHAUSTED),
}
resource_items = {
    ("supply-a", Position(2, 1), Resource(ResourceType.SUPPLY, 1)),
    ("supply-b", Position(3, 1), Resource(ResourceType.SUPPLY, 3)),
    ("loot-a", Position(3, 2), Resource(ResourceType.LOOT, 2)),
    ("loot-b", Position(1, 1), Resource(ResourceType.LOOT, 1)),
    ("loot-c", Position(4, 1), Resource(ResourceType.LOOT, 1)),
    ("loot-d", Position(1, 2), Resource(ResourceType.LOOT, 4)),
}
state = WorldState.create(7, agents, {p: r for _, p, r in resource_items})
spec_hash = static_hash(spec)
rng = DeterministicRng(derive_seed(2026, "policy", "agent_01"))

print(json.dumps({
    "probe_hash": hash("agent_01"),
    "input_order": [[a.agent_id for a in agents], [tag for tag, _, _ in resource_items]],
    "state_order": [[a.agent_id for a in state.agents], [list(p) for p in state.resources]],
    "agent_ids": list(spec.agent_ids),
    "static_hash": spec_hash,
    "checksum": state_checksum(spec_hash, state),
    "seeds": [derive_seed(2026, "world", "exit"), derive_seed(spec.collision_seed, 7, "agent_03")],
    "rng": [rng.randbelow(100) for _ in range(10)],
    "shuffle": rng.shuffle(sorted(ids)),
}))
"""


def run_with_hash_seed(hash_seed: str) -> dict[str, object]:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    parsed: dict[str, object] = json.loads(result.stdout)
    return parsed


def test_checksum_and_seeds_do_not_depend_on_hash_seed() -> None:
    """T-F01-06: PYTHONHASHSEED=0과 =12345에서 state_checksum과 derive_seed 값이 같다."""
    a = run_with_hash_seed("0")
    b = run_with_hash_seed("12345")

    # 두 프로세스에서 문자열 해시와 set 순회 순서가 실제로 달랐는지 먼저 확인한다.
    # 같으면 코어가 입력 순서에 기대더라도 이 테스트가 잡지 못한다.
    assert a.pop("probe_hash") != b.pop("probe_hash")
    assert a.pop("input_order") != b.pop("input_order")
    assert a == b
