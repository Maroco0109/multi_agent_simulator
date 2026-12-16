"""기록 파일의 형식(F08, PLAN §8.1, DD-13·20).

여기 함수는 Runner·엔진의 결과를 JSON으로 쓸 수 있는 dict로 바꿀 뿐 파일을 다루지 않는다. 좌표는
`[x, y]`, Enum은 `.name`이고, 상태는 체크섬과 같은 정규화 dict(`state_to_canonical`, DD-13)를 쓴다.
그래서 기록된 `state`의 `canonical_json` SHA-256이 그 줄의 `checksum`과 같다.

파일은 `dumps_*`로 쓴다. `ensure_ascii=True`라서 정책이 낸 문자열에 짝 없는 서로게이트가 있어도
`\\ud800`처럼 이스케이프되어 UTF-8 쓰기에서 깨지지 않고, 파일은 항상 ASCII다.

`summary.json`의 `metrics`(F09)만 float(비율·평균)을 담는다. 상태와 체크섬 쪽(DD-13)은 그대로
float이 없다.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import fields
from typing import cast

from mas_sandbox.core.canonical import JsonValue, state_checksum, state_to_canonical
from mas_sandbox.core.engine import AgentTickRecord, ResourceChange
from mas_sandbox.core.models import Position, TileType, WorldSpec, WorldState
from mas_sandbox.core.observation import PublicRules
from mas_sandbox.runner import AgentDecisionRecord, EpisodeResult, Fallback, TickFrame
from mas_sandbox.scenarios.config import ScoreWeights
from mas_sandbox.telemetry.metrics import compute_metrics

SCHEMA_VERSION = 1
"""기록 파일 형식의 버전. 필드의 뜻이나 구조가 바뀌면 올린다(읽는 쪽은 F10 DD-23).

F09에서 `summary.json`에 `metrics` 키를 더했지만 올리지 않았다. 있던 필드의 뜻은 그대로이고,
F09 전 기록에는 `metrics`가 없을 뿐이다(읽는 쪽은 없으면 지표를 다시 계산하면 된다).
"""

_TILE_CHARS = {TileType.WALL: "#", TileType.EMPTY: ".", TileType.EXIT: "E"}
"""`initial_state.json`의 격자 문자. 맵 파일(DD-16)과 같지만 시작점 숫자와 고르지 않은 탈출구
후보는 이미 EMPTY라 없다."""


def _xy(p: Position) -> list[JsonValue]:
    return [p.x, p.y]


def spec_to_dict(spec: WorldSpec) -> dict[str, JsonValue]:
    """`WorldSpec`을 다시 만들 수 있는 정보. 격자는 행 문자열 목록(`#` 벽, `.` 빈 칸, `E` 탈출구).

    F10이 이 dict로 spec을 다시 만들어 `static_hash`를 맞춰 본다(DD-21).
    """
    return {
        "grid": ["".join(_TILE_CHARS[tile] for tile in row) for row in spec.grid.tiles],
        "rules": {f.name: getattr(spec.rules, f.name) for f in fields(spec.rules)},
        "agent_ids": list(spec.agent_ids),
        "collision_seed": spec.collision_seed,
    }


def initial_state_to_dict(
    spec: WorldSpec, spec_hash: str, state: WorldState, public_rules: PublicRules
) -> dict[str, JsonValue]:
    """`initial_state.json`. `state`는 tick 0 정규화 dict, `checksum`은 그 체크섬이다."""
    return {
        "schema_version": SCHEMA_VERSION,
        "spec": spec_to_dict(spec),
        "public_rules": dict(public_rules.to_dict()),
        "static_hash": spec_hash,
        "state": state_to_canonical(spec_hash, state),
        "checksum": state_checksum(spec_hash, state),
    }


def _fallback(fallback: Fallback | None) -> JsonValue:
    if fallback is None:
        return None
    return {"reason": fallback.reason, "detail": fallback.detail}


ENGINE_AGENT_KEYS = (
    "agent_id",
    "submitted_action",
    "applied_action",
    "outcome",
    "position_before",
    "position_after",
    "energy_before",
    "energy_after",
    "inventory_before",
    "inventory_after",
    "status_after",
    "collected",
)
"""`record_to_dict()`의 키. F10 검증은 기록된 Agent 항목에서 이 키만 엔진 결과와 비교한다."""


def record_to_dict(record: AgentTickRecord) -> dict[str, JsonValue]:
    """Agent 기록 중 엔진이 정하는 필드만, 파일에 쓰는 순서대로.

    F10 검증은 엔진을 다시 돌려 이 dict를 만들고 기록된 Agent 항목의 같은 키와 비교한다.
    정책·Runner가 정하는 필드(`policy_id`, `requested_action`, `fallback`, `reason_summary`,
    `metadata`, `latency_ns`)는 엔진으로 다시 만들 수 없어 넣지 않는다.
    """
    return {
        "agent_id": record.agent_id,
        "submitted_action": dict(record.submitted.to_dict()),
        "applied_action": dict(record.applied.to_dict()),
        "outcome": record.outcome.name,
        "position_before": _xy(record.position_before),
        "position_after": _xy(record.position_after),
        "energy_before": record.energy_before,
        "energy_after": record.energy_after,
        "inventory_before": record.inventory_before,
        "inventory_after": record.inventory_after,
        "status_after": record.status_after.name,
        "collected": None if record.collected is None else record.collected.name,
    }


def agent_to_dict(record: AgentTickRecord, decision: AgentDecisionRecord) -> dict[str, JsonValue]:
    """Agent 하나의 한 Tick 기록. 엔진 기록(`record`)과 Runner의 결정 기록(`decision`)을 합친다.

    `requested_action`은 정책이 낸 행동(fallback이면 `None`), `submitted_action`은 엔진에 넣은 행동
    (fallback이면 WAIT), `applied_action`은 실제로 적용된 행동(실패하면 WAIT, DD-06)이다.
    `metadata`는 키 순으로 쓴다(정책이 dict를 만든 순서가 기록 바이트에 닿지 않게).
    """
    if record.agent_id != decision.agent_id:
        raise ValueError(f"엔진 기록 {record.agent_id}와 결정 기록 {decision.agent_id}가 다르다")
    engine = record_to_dict(record)
    # dict 표시는 왼쪽부터 평가된다. 앞의 두 pop이 끝난 뒤 `**engine`이 남은 키(applied_action부터
    # collected까지)를 원래 순서대로 펼친다.
    return {
        "agent_id": engine.pop("agent_id"),
        "policy_id": decision.policy_id,
        "requested_action": None if decision.requested is None else dict(decision.requested),
        "submitted_action": engine.pop("submitted_action"),
        "fallback": _fallback(decision.fallback),
        **engine,
        "reason_summary": decision.reason_summary,
        "metadata": dict(sorted(decision.metadata.items())),
        "latency_ns": decision.latency_ns,
    }


def resource_change_to_dict(change: ResourceChange) -> dict[str, JsonValue]:
    return {
        "position": _xy(change.position),
        "type": change.type.name,
        "amount_before": change.amount_before,
        "amount_after": change.amount_after,
    }


def event_to_dict(
    frame: TickFrame, spec_hash: str, *, record_observations: bool
) -> dict[str, JsonValue]:
    """`events.jsonl`의 한 줄(DD-20). Tick 하나의 모든 Agent 기록과 그 Tick 뒤 상태를 담는다.

    `reason_summary`·`metadata`·`latency_ns`·`observations`는 체크섬 대상(`state`)이 아니다.
    `observations`(그 Tick을 ACTIVE로 시작한 Agent의 관측, agent_id 순)는 `record_observations`가
    참일 때만 키가 생긴다.
    """
    result = frame.result
    if len(result.records) != len(frame.decisions):
        raise ValueError(
            f"tick {result.tick}: 엔진 기록 {len(result.records)}개와 "
            f"결정 기록 {len(frame.decisions)}개의 수가 다르다"
        )
    event: dict[str, JsonValue] = {
        "schema_version": SCHEMA_VERSION,
        "tick": result.tick,
        "priority": list(result.priority),
        "agents": [
            agent_to_dict(record, decision)
            for record, decision in zip(result.records, frame.decisions, strict=True)
        ],
        "resource_changes": [resource_change_to_dict(c) for c in result.resource_changes],
        "state": state_to_canonical(spec_hash, result.state),
        "checksum": result.checksum,
        "terminated": result.terminated,
        "termination_reason": result.termination_reason,
    }
    if record_observations:
        event["observations"] = {
            # `to_dict()`는 값 타입을 `object`로 선언했지만 내용은 JSON 값뿐이다(F04).
            agent_id: cast(JsonValue, observation.to_dict())
            for agent_id, observation in frame.observations.items()
        }
    return event


def completed_summary(
    result: EpisodeResult, events: Sequence[Mapping[str, object]], weights: ScoreWeights
) -> dict[str, object]:
    """정상 종료한 실행의 `summary.json`. `metrics`는 `events`(이 실행의 events 줄 dict)로 계산한다.

    `metrics`는 파일에서 읽은 줄로 `compute_metrics()`를 다시 불러도 같은 값이다(F09).
    """
    summary: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "status": "completed",
        "termination_reason": result.termination_reason,
        "ticks_run": result.ticks_run,
        "final_checksum": result.final_checksum,
        "agents": [
            {
                "agent_id": agent.agent_id,
                "policy_id": agent.policy_id,
                "status": agent.status.name,
                "inventory": agent.inventory,
                "score": agent.score,
                "survival_ticks": agent.survival_ticks,
            }
            for agent in result.agents
        ],
    }
    summary["metrics"] = compute_metrics(events, summary, weights)
    return summary


def error_to_dict(error: BaseException) -> dict[str, JsonValue]:
    """`{"type", "message"}`. 메시지를 만드는 코드가 예외를 내도 기록은 남긴다."""
    try:
        message = str(error)
    except Exception:
        message = "<메시지를 읽을 수 없음>"
    return {"type": type(error).__name__, "message": message}


def failed_summary(error: BaseException, last_tick: int) -> dict[str, JsonValue]:
    """실패한 실행의 `summary.json`. `last_tick`은 마지막으로 끝난(기록된) Tick이다."""
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "failed",
        "error": error_to_dict(error),
        "last_tick": last_tick,
    }


def dumps_line(obj: JsonValue) -> str:
    """`events.jsonl` 한 줄(줄바꿈 제외). 공백 없는 ASCII JSON이고 키는 넣은 순서 그대로다."""
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def dumps_document(obj: object) -> str:
    """manifest·초기 상태·요약 파일 내용. 사람이 읽기 쉽게 들여 쓴 ASCII JSON과 끝 줄바꿈.

    `JsonValue`와 달리 float을 받는다(`summary.json`의 지표). NaN·inf는 `allow_nan=False`로 막는다.
    """
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, indent=2) + "\n"
