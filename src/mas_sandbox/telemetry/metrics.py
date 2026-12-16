"""지표 계산(F09, PLAN §9.1, DD-02·06).

입력은 `events.jsonl`의 줄(dict)과 `summary.json`이다. 실행 중 기록기(`RunRecorder`)는 방금 쓴 줄을,
나중에 분석하는 쪽은 파일에서 읽은 줄을 같은 함수에 넣는다. 그래서 `summary.json`의 `metrics`와
저장된 파일로 다시 계산한 값이 같다.

Agent 지표의 정의는 `docs/design/F09-metrics-experiment.md` "지표 정의" 표를 따른다.

- `invalid_rate` = (Invalid Outcome 수 + `BAD_RETURN` 수) / 결정 수. Invalid Outcome은 DD-06 표의
  "Invalid" 행이다. `BAD_RETURN`은 WAIT으로 바뀌어 엔진에서 SUCCESS가 되므로 두 번 세지 않는다.
- `conflict_rate` = `COLLISION_LOST` 수 / 제출한 MOVE 수. 제출한 MOVE가 없으면 `None`.
- `fallback_rate` = fallback(`POLICY_ERROR`·`BAD_RETURN`) 수 / 결정 수.
- 판단 시간 백분위는 nearest-rank(정렬한 값의 `ceil(p/100 × n)`번째)다. 판단 시간은 실제로 잰
  값이라 실행마다 다르다. 결정론 비교에서는 `LATENCY_METRICS`를 뺀다.
- `revisit_rate` = (방문 수 − 고유 칸 수) / 방문 수. 방문은 시작 칸과 매 Tick `position_after`다.

결정이 0번인 Agent(기록에 한 줄도 없는 Agent)는 비율·판단 시간·방문 지표가 `None`이다.

에피소드 값 중 비교(F09 `paired.csv`)에 쓰는 숫자는 `episode_values()`가 `Fraction`으로 정확히
계산한다. 탈출률 1/3을 float으로 평균 내면 같은 값끼리도 끝자리가 달라져 동률 판정이 흔들리기
때문이다. 파일에는 float으로 쓴다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from mas_sandbox.scenarios.config import ScoreWeights

type MetricValue = int | float | str | None

INVALID_OUTCOMES = frozenset(
    {
        "OUT_OF_BOUNDS",
        "BLOCKED_WALL",
        "BLOCKED_OCCUPIED",
        "NO_RESOURCE",
        "SUPPLY_FULL",
        "NOT_ON_EXIT",
    }
)
"""Invalid로 세는 Outcome 이름(DD-06). 나머지 둘은 SUCCESS와 Conflict(`COLLISION_LOST`)다."""

AGENT_METRICS = (
    "final_status",
    "extracted",
    "secured_loot",
    "raw_loot",
    "supplies",
    "score",
    "survival_ticks",
    "decisions",
    "invalid_rate",
    "conflict_rate",
    "fallback_rate",
    "latency_mean_ns",
    "latency_p50_ns",
    "latency_p95_ns",
    "revisit_rate",
)
"""Agent 지표 이름. `summary.json`과 `agents.csv`의 열 순서다."""

LATENCY_METRICS = ("latency_mean_ns", "latency_p50_ns", "latency_p95_ns")
"""실행마다 달라지는 지표. 결정론 비교에서 뺀다."""

NUMERIC_AGENT_METRICS = tuple(m for m in AGENT_METRICS if m != "final_status")
"""집계(평균·표준편차 등)할 수 있는 Agent 지표."""

EPISODE_METRICS = (
    "extraction_rate",
    "total_secured_loot",
    "team_score",
    "termination_reason",
    "ticks_run",
)
"""에피소드 지표 이름(`summary.json`의 `metrics.episode` 키 순서)."""

PAIRED_METRICS = ("extraction_rate", "total_secured_loot", "team_score", "ticks_run")
"""쌍 비교에 쓸 수 있는 에피소드 지표(숫자인 것)."""


def _get[T](mapping: Mapping[str, object], key: str, kind: type[T], where: str) -> T:
    value = mapping.get(key)
    # bool은 int의 하위 클래스라 int 자리에 true가 들어오지 않게 따로 막는다.
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ValueError(f"{where}: {key}가 {kind.__name__}이 아니다: {value!r}")
    return value


def _mapping(mapping: Mapping[str, object], key: str, where: str) -> Mapping[str, object]:
    value = mapping.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}: {key}가 객체가 아니다: {value!r}")
    return value


def _position(record: Mapping[str, object], key: str, where: str) -> tuple[int, int]:
    value = record.get(key)
    if (
        not isinstance(value, list | tuple)
        or len(value) != 2
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        raise ValueError(f"{where}: {key}가 [x, y]가 아니다: {value!r}")
    return value[0], value[1]


def agent_records(
    events: Sequence[Mapping[str, object]], agent_id: str
) -> list[Mapping[str, object]]:
    """`agent_id`의 Tick별 기록을 Tick 순으로. 그 Agent가 ACTIVE로 시작한 Tick만 있다."""
    records: list[Mapping[str, object]] = []
    for event in events:
        agents = event.get("agents")
        if not isinstance(agents, list):
            raise ValueError(f"tick {event.get('tick')!r}: agents가 목록이 아니다")
        for record in agents:
            if not isinstance(record, Mapping):
                raise ValueError(f"tick {event.get('tick')!r}: Agent 기록이 객체가 아니다")
            if record.get("agent_id") == agent_id:
                records.append(record)
    return records


def _nearest_rank(ordered: Sequence[int], percent: int) -> int:
    """nearest-rank 백분위. `ordered`는 비어 있지 않은 오름차순 목록이다."""
    rank = -(-percent * len(ordered) // 100)  # ceil(percent × n / 100)
    return ordered[max(rank, 1) - 1]


def _status_and_inventory(final: Mapping[str, object], where: str) -> tuple[str, int]:
    return _get(final, "status", str, where), _get(final, "inventory", int, where)


def agent_metrics(
    events: Sequence[Mapping[str, object]],
    agent_id: str,
    final: Mapping[str, object],
    weights: ScoreWeights,
) -> dict[str, MetricValue]:
    """Agent 하나의 지표(`AGENT_METRICS` 순서).

    `final`은 그 Agent의 최종 `status`·`inventory`를 담은 dict(`summary.json`의 `agents` 항목)이다.
    점수는 F02 `score()`와 같은 식(탈출했을 때만 `loot × 인벤토리 + extraction`)으로 계산한다.
    """
    where = f"{agent_id} 최종 상태"
    status, inventory = _status_and_inventory(final, where)
    records = agent_records(events, agent_id)
    extracted = 1 if status == "EXTRACTED" else 0
    secured = inventory if extracted else 0

    decisions = len(records)
    invalid = conflicts = moves = fallbacks = raw_loot = supplies = 0
    latencies: list[int] = []
    visits: list[tuple[int, int]] = []
    for record in records:
        tick_where = f"{agent_id} tick 기록"
        outcome = _get(record, "outcome", str, tick_where)
        submitted = _mapping(record, "submitted_action", tick_where)
        fallback = record.get("fallback")
        if fallback is not None:
            fallbacks += 1
            reason = _get(_mapping(record, "fallback", tick_where), "reason", str, tick_where)
            if reason == "BAD_RETURN":
                invalid += 1
        if outcome in INVALID_OUTCOMES:
            invalid += 1
        if submitted.get("type") == "MOVE":
            moves += 1
            if outcome == "COLLISION_LOST":
                conflicts += 1
        collected = record.get("collected")
        if collected == "LOOT":
            raw_loot += 1
        elif collected == "SUPPLY":
            supplies += 1
        latencies.append(_get(record, "latency_ns", int, tick_where))
        if not visits:
            visits.append(_position(record, "position_before", tick_where))
        visits.append(_position(record, "position_after", tick_where))

    latencies.sort()
    return {
        "final_status": status,
        "extracted": extracted,
        "secured_loot": secured,
        "raw_loot": raw_loot,
        "supplies": supplies,
        "score": weights.loot * secured + weights.extraction * extracted,
        "survival_ticks": decisions,
        "decisions": decisions,
        "invalid_rate": invalid / decisions if decisions else None,
        "conflict_rate": conflicts / moves if moves else None,
        "fallback_rate": fallbacks / decisions if decisions else None,
        "latency_mean_ns": sum(latencies) / decisions if decisions else None,
        "latency_p50_ns": _nearest_rank(latencies, 50) if decisions else None,
        "latency_p95_ns": _nearest_rank(latencies, 95) if decisions else None,
        "revisit_rate": (len(visits) - len(set(visits))) / len(visits) if visits else None,
    }


def _summary_agents(summary: Mapping[str, object]) -> list[Mapping[str, object]]:
    agents = summary.get("agents")
    if not isinstance(agents, list) or not all(isinstance(a, Mapping) for a in agents):
        raise ValueError("summary: agents가 객체 목록이 아니다")
    return list(agents)


def episode_values(summary: Mapping[str, object]) -> dict[str, Fraction]:
    """쌍 비교용 에피소드 숫자 지표(`PAIRED_METRICS`)를 정확한 분수로.

    `summary`는 정상 종료한 `summary.json`이다(`agents`의 `status`·`inventory`·`score`와
    `ticks_run`을 쓴다).
    """
    agents = _summary_agents(summary)
    if not agents:
        raise ValueError("summary: Agent가 없다")
    extracted = secured = team_score = 0
    for agent in agents:
        status, inventory = _status_and_inventory(agent, "summary agents")
        if status == "EXTRACTED":
            extracted += 1
            secured += inventory
        team_score += _get(agent, "score", int, "summary agents")
    return {
        "extraction_rate": Fraction(extracted, len(agents)),
        "total_secured_loot": Fraction(secured),
        "team_score": Fraction(team_score),
        "ticks_run": Fraction(_get(summary, "ticks_run", int, "summary")),
    }


def episode_metrics(summary: Mapping[str, object]) -> dict[str, MetricValue]:
    """에피소드 지표(`EPISODE_METRICS` 순서). 탈출률만 float이고 나머지 숫자는 int다."""
    values = episode_values(summary)
    return {
        "extraction_rate": float(values["extraction_rate"]),
        "total_secured_loot": int(values["total_secured_loot"]),
        "team_score": int(values["team_score"]),
        "termination_reason": _get(summary, "termination_reason", str, "summary"),
        "ticks_run": int(values["ticks_run"]),
    }


def compute_metrics(
    events: Sequence[Mapping[str, object]],
    summary: Mapping[str, object],
    weights: ScoreWeights,
) -> dict[str, object]:
    """`summary.json`의 `metrics` 블록: `{"episode": {...}, "agents": [{agent_id, ...}, ...]}`.

    `agents`는 `summary["agents"]` 순서(agent_id 순)다.
    """
    agents: list[object] = []
    for final in _summary_agents(summary):
        agent_id = _get(final, "agent_id", str, "summary agents")
        agents.append(
            {
                "agent_id": agent_id,
                "policy_id": _get(final, "policy_id", str, "summary agents"),
                **agent_metrics(events, agent_id, final, weights),
            }
        )
    return {"episode": episode_metrics(summary), "agents": agents}


def weights_from_manifest(manifest: Mapping[str, object]) -> ScoreWeights:
    """기록의 `manifest.json`에서 점수 가중치(`scenario.score`)를 꺼낸다."""
    score = _mapping(_mapping(manifest, "scenario", "manifest"), "score", "manifest scenario")
    return ScoreWeights(
        loot=_get(score, "loot", int, "manifest scenario.score"),
        extraction=_get(score, "extraction", int, "manifest scenario.score"),
    )
