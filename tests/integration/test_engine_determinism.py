"""F05 인수 테스트 T-F05-11: 같은 스크립트 에피소드를 `PYTHONHASHSEED`가 다른 하위 프로세스에서
돌려도 Tick별 체크섬 열이 같다(DD-14).

하위 프로세스는 두 에피소드를 돌린다.
- 초안 맵 시드 42(F02 `generate_world`, Agent 3명)
- 5×5 테스트 맵에 Agent 5명

행동은 `DeterministicRng`로 고르고, 행동 맵은 ACTIVE Agent id를 `set`으로 한 번 거쳐 만든다.
문자열 set의 순회 순서는 `PYTHONHASHSEED`마다 달라서, 엔진이 맵 삽입 순서를 쓰면 체크섬이
프로세스마다 달라진다. Agent 3명짜리 set은 두 시드에서 순서가 우연히 같을 수 있어(F01에서 겪음)
5명짜리 에피소드를 두고, 두 프로세스의 삽입 순서가 실제로 달랐는지도 확인한다.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"

SCRIPT = r"""
import json
import sys
from pathlib import Path

from mas_sandbox.core.actions import CANDIDATE_ACTIONS
from mas_sandbox.core.engine import step
from mas_sandbox.core.models import (
    AgentState, AgentStatus, GridMap, Position, Resource, ResourceType, Rules, TileType,
    WorldSpec, WorldState,
)
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world


def run(spec, state, seed):
    rng = DeterministicRng(seed)
    checksums, orders = [], []
    while True:
        # id를 정렬해 난수를 뽑고(결과 고정), 맵에는 set 순회 순서로 넣는다(삽입 순서만 흔듦).
        chosen = {i: rng.choice(CANDIDATE_ACTIONS) for i in state.active_ids()}
        actions = {i: chosen[i] for i in set(chosen)}
        orders.append(list(actions))
        result = step(spec, state, actions)
        checksums.append(result.checksum)
        state = result.state
        if result.terminated:
            return {"checksums": checksums, "orders": orders,
                    "reason": result.termination_reason, "final_tick": state.tick}


config = load_scenario_config(Path(sys.argv[1]))
draft = run(*generate_world(config, 42), seed=11)

E, W, X = TileType.EMPTY, TileType.WALL, TileType.EXIT
grid = GridMap(5, 5, (
    (E, E, E, E, X),
    (E, W, E, E, E),
    (E, E, E, E, E),
    (E, E, E, W, E),
    (E, E, E, E, E),
))
rules = Rules(max_ticks=40, initial_energy=30, max_energy=100, energy_per_tick=1,
              supply_gain=20, vision_radius=3)
ids = ["agent_01", "agent_02", "agent_03", "agent_04", "agent_05"]
cells = [Position(0, 0), Position(2, 0), Position(2, 2), Position(4, 2), Position(0, 4)]
agents = [AgentState(i, p, 30, 0, AgentStatus.ACTIVE) for i, p in zip(ids, cells)]
resources = {
    Position(1, 0): Resource(ResourceType.LOOT, 2),
    Position(3, 1): Resource(ResourceType.SUPPLY, 1),
    Position(1, 2): Resource(ResourceType.LOOT, 1),
    Position(4, 4): Resource(ResourceType.SUPPLY, 3),
}
spec = WorldSpec(grid, rules, tuple(ids), derive_seed(2026, "collision"))
crowded = run(spec, WorldState.create(0, agents, resources), seed=12)

print(json.dumps({"probe_hash": hash("agent_01"), "draft": draft, "crowded": crowded}))
"""


def run_with_hash_seed(hash_seed: str) -> dict[str, object]:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(CONFIG)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    parsed: dict[str, object] = json.loads(result.stdout)
    return parsed


def test_tick_checksums_match_across_hash_seeds() -> None:
    """T-F05-11: `PYTHONHASHSEED=0`과 `=999`에서 Tick별 체크섬 열이 같다."""
    a = run_with_hash_seed("0")
    b = run_with_hash_seed("999")

    # 두 프로세스의 문자열 해시가 실제로 달랐다(테스트 전제).
    assert a["probe_hash"] != b["probe_hash"]
    for name in ("draft", "crowded"):
        ea, eb = a[name], b[name]
        assert isinstance(ea, dict) and isinstance(eb, dict)
        assert ea["checksums"] == eb["checksums"]
        assert (ea["reason"], ea["final_tick"]) == (eb["reason"], eb["final_tick"])
        assert len(ea["checksums"]) == ea["final_tick"]
        assert len(set(ea["checksums"])) == len(ea["checksums"])  # Tick마다 상태가 다르다

    # 5명 에피소드는 행동 맵 삽입 순서가 두 프로세스에서 실제로 달랐다(빈 통과 방지).
    crowded_a, crowded_b = a["crowded"], b["crowded"]
    assert isinstance(crowded_a, dict) and isinstance(crowded_b, dict)
    assert crowded_a["orders"] != crowded_b["orders"]
    draft = a["draft"]
    assert isinstance(draft, dict) and draft["final_tick"] > 50
