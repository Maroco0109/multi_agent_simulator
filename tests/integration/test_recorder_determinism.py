"""F08 T-F08-05(기록 결정론)와, 기록만으로 엔진을 다시 돌릴 수 있는지(F10 준비) 확인한다."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from mas_sandbox.core import engine
from mas_sandbox.core.actions import Action
from mas_sandbox.core.canonical import static_hash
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

ROOT = Path(__file__).resolve().parents[2]
LATENCY = re.compile(rb'"latency_ns":\d+')
SUMMARY_LATENCY = re.compile(rb'"(latency_(?:mean|p50|p95)_ns)": [0-9.]+')
"""`summary.json` 지표(F09)의 판단 시간. 실제로 잰 값이라 실행마다 다르다."""
TILES = {"#": TileType.WALL, ".": TileType.EMPTY, "E": TileType.EXIT}


def record_in_subprocess(out: Path, hash_seed: str, *extra: str) -> Path:
    result = subprocess.run(
        [sys.executable, "-m", "mas_sandbox", "run", "--scenario", "resource_race"]
        + ["--seed", "42", "--policies", "random,greedy,greedy", "--out", str(out), *extra],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        cwd=ROOT,
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
    )
    assert result.returncode == 0, result.stderr
    (run_dir,) = out.iterdir()
    assert f"기록 {run_dir}" in result.stdout
    return run_dir


def test_same_seed_records_are_byte_identical_except_latency(tmp_path: Path) -> None:
    """T-F08-05: 같은 시드 두 실행(서로 다른 `--out`, 서로 다른 `PYTHONHASHSEED`)의 events에서
    `latency_ns`만 빼면 바이트 단위로 같다. manifest는 `run_id`·`created_at`만 다르다.
    summary는 판단 시간 지표(F09 `latency_*_ns`)만 빼면 바이트 단위로 같다."""
    first = record_in_subprocess(tmp_path / "a", "0")
    second = record_in_subprocess(tmp_path / "b", "12345")

    events = [(d / "events.jsonl").read_bytes() for d in (first, second)]
    assert LATENCY.search(events[0]) is not None
    assert LATENCY.sub(b'"latency_ns":0', events[0]) == LATENCY.sub(b'"latency_ns":0', events[1])
    # latency는 실제로 재는 값이라 두 실행에서 대개 다르다. 같으면 위 비교가 latency 제거 없이도
    # 통과한 것이라 검사가 약해지므로, 적어도 한 값은 달랐는지 본다.
    assert events[0] != events[1]
    initial = [(d / "initial_state.json").read_bytes() for d in (first, second)]
    assert initial[0] == initial[1]
    summaries = [(d / "summary.json").read_bytes() for d in (first, second)]
    assert len(SUMMARY_LATENCY.findall(summaries[0])) == 3 * 3  # Agent 3명 × 지표 3개
    masked = [SUMMARY_LATENCY.sub(rb'"\1": 0', s) for s in summaries]
    assert masked[0] == masked[1]

    manifests = [
        json.loads((d / "manifest.json").read_text(encoding="ascii")) for d in (first, second)
    ]
    volatile = {"run_id", "created_at"}
    assert {k: v for k, v in manifests[0].items() if k not in volatile} == {
        k: v for k, v in manifests[1].items() if k not in volatile
    }
    assert [m["run_id"] for m in manifests] == [first.name, second.name]


def _spec(doc: dict[str, Any]) -> WorldSpec:
    rows = doc["grid"]
    return WorldSpec(
        grid=GridMap(
            width=len(rows[0]),
            height=len(rows),
            tiles=tuple(tuple(TILES[c] for c in row) for row in rows),
        ),
        rules=Rules(**doc["rules"]),
        agent_ids=tuple(doc["agent_ids"]),
        collision_seed=doc["collision_seed"],
    )


def _state(doc: dict[str, Any]) -> WorldState:
    return WorldState.create(
        doc["tick"],
        (
            AgentState(agent_id, Position(x, y), energy, inventory, AgentStatus[status])
            for agent_id, x, y, energy, inventory, status in doc["agents"]
        ),
        {
            Position(x, y): Resource(ResourceType[kind], amount)
            for x, y, kind, amount in doc["resources"]
        },
    )


def test_record_alone_reproduces_every_checksum(tmp_path: Path) -> None:
    """`initial_state.json`의 spec·상태에서 출발해 각 줄의 `submitted_action`으로 엔진을 다시 돌리면
    모든 Tick의 상태와 체크섬이 기록과 같다. 정책은 부르지 않는다(DD-21 검증 방식의 준비)."""
    run_dir = record_in_subprocess(tmp_path / "out", "0", "--no-record-observations")
    initial = json.loads((run_dir / "initial_state.json").read_text(encoding="ascii"))
    spec = _spec(initial["spec"])
    assert static_hash(spec) == initial["static_hash"]  # 기록된 spec만으로 같은 월드다

    state = _state(initial["state"])
    lines = (run_dir / "events.jsonl").read_text(encoding="ascii").splitlines()
    for line in lines:
        event = json.loads(line)
        actions = {a["agent_id"]: Action.from_dict(a["submitted_action"]) for a in event["agents"]}
        result = engine.step(spec, state, actions)
        assert result.checksum == event["checksum"], event["tick"]
        assert _state(event["state"]) == result.state
        state = result.state
    assert result.terminated
    summary = json.loads((run_dir / "summary.json").read_text(encoding="ascii"))
    assert summary["ticks_run"] == len(lines)
    assert summary["final_checksum"] == result.checksum
