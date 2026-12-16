"""지표 계산 테스트: F09 T-F09-01과 지표 정의 세부, 기록기의 `summary.json` `metrics`."""

import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from mas_sandbox.core.actions import Outcome
from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import ScenarioConfig, ScoreWeights, load_scenario_config
from mas_sandbox.telemetry import RunRecorder
from mas_sandbox.telemetry.metrics import (
    AGENT_METRICS,
    EPISODE_METRICS,
    INVALID_OUTCOMES,
    agent_metrics,
    compute_metrics,
    episode_metrics,
    episode_values,
    weights_from_manifest,
)

ROOT = Path(__file__).resolve().parents[2]
WEIGHTS = ScoreWeights(loot=10, extraction=20)

MOVE_E = {"type": "MOVE", "direction": "E"}
MOVE_S = {"type": "MOVE", "direction": "S"}
MOVE_W = {"type": "MOVE", "direction": "W"}
MOVE_N = {"type": "MOVE", "direction": "N"}
COLLECT = {"type": "COLLECT"}
EXTRACT = {"type": "EXTRACT"}
WAIT = {"type": "WAIT"}


def record(
    agent_id: str,
    submitted: dict[str, str],
    outcome: str,
    before: tuple[int, int],
    after: tuple[int, int],
    *,
    latency: int = 1000,
    collected: str | None = None,
    fallback: str | None = None,
) -> dict[str, Any]:
    """events 줄의 Agent 기록 중 지표가 읽는 필드만 담은 dict(F08 형식)."""
    return {
        "agent_id": agent_id,
        "submitted_action": submitted,
        "fallback": None if fallback is None else {"reason": fallback, "detail": "x"},
        "outcome": outcome,
        "position_before": list(before),
        "position_after": list(after),
        "collected": collected,
        "latency_ns": latency,
    }


def hand_made_events() -> list[dict[str, Any]]:
    """T-F09-01의 10 Tick. agent_01: MOVE 6회(BLOCKED_WALL 2, COLLISION_LOST 1), LOOT COLLECT 2,
    BAD_RETURN 1, 마지막 EXTRACT 1. agent_02는 Tick 1~3만 있다(다른 Agent 기록이 섞이지 않는지)."""
    a = "agent_01"
    agent_01 = [
        record(a, MOVE_E, "SUCCESS", (1, 1), (2, 1), latency=300),
        record(a, MOVE_E, "BLOCKED_WALL", (2, 1), (2, 1), latency=100),
        record(a, MOVE_S, "SUCCESS", (2, 1), (2, 2), latency=1000),
        record(a, COLLECT, "SUCCESS", (2, 2), (2, 2), latency=200, collected="LOOT"),
        record(a, MOVE_W, "COLLISION_LOST", (2, 2), (2, 2), latency=900),
        record(a, WAIT, "SUCCESS", (2, 2), (2, 2), latency=500, fallback="BAD_RETURN"),
        record(a, MOVE_N, "BLOCKED_WALL", (2, 2), (2, 2), latency=400),
        record(a, MOVE_E, "SUCCESS", (2, 2), (3, 2), latency=800),
        record(a, COLLECT, "SUCCESS", (3, 2), (3, 2), latency=600, collected="LOOT"),
        record(a, EXTRACT, "SUCCESS", (3, 2), (3, 2), latency=700),
    ]
    events: list[dict[str, Any]] = []
    for tick, mine in enumerate(agent_01, start=1):
        agents = [mine]
        if tick <= 3:
            agents.append(
                record("agent_02", MOVE_W, "COLLISION_LOST", (9, 9), (9, 9), collected="SUPPLY")
            )
        events.append({"tick": tick, "agents": agents})
    return events


def test_hand_made_ten_ticks() -> None:
    """T-F09-01: invalid 0.3, fallback 0.1, conflict 1/6, secured_loot 2, score 40."""
    final = {"agent_id": "agent_01", "status": "EXTRACTED", "inventory": 2}
    metrics = agent_metrics(hand_made_events(), "agent_01", final, WEIGHTS)

    assert list(metrics) == list(AGENT_METRICS)
    assert metrics["invalid_rate"] == 0.3  # (BLOCKED_WALL 2 + BAD_RETURN 1) / 10
    assert metrics["fallback_rate"] == 0.1
    assert metrics["conflict_rate"] == 1 / 6
    assert metrics["secured_loot"] == 2
    assert metrics["score"] == 40
    assert metrics["final_status"] == "EXTRACTED"
    assert metrics["extracted"] == 1
    assert (metrics["raw_loot"], metrics["supplies"]) == (2, 0)
    assert metrics["decisions"] == metrics["survival_ticks"] == 10
    # 판단 시간 100..1000: 평균 550, nearest-rank p50 = 5번째(500), p95 = ceil(9.5) = 10번째(1000)
    assert (metrics["latency_mean_ns"], metrics["latency_p50_ns"]) == (550.0, 500)
    assert metrics["latency_p95_ns"] == 1000
    # 방문 11번(시작 칸 + 10 Tick), 고유 칸 4개(1,1)(2,1)(2,2)(3,2)
    assert metrics["revisit_rate"] == 7 / 11


def test_other_agent_records_are_separate() -> None:
    """agent_02는 Tick 1~3의 기록만 쓴다. 결정 3번, MOVE 3번 모두 COLLISION_LOST."""
    final = {"status": "EXHAUSTED", "inventory": 0}
    metrics = agent_metrics(hand_made_events(), "agent_02", final, WEIGHTS)

    assert metrics["decisions"] == 3
    assert metrics["conflict_rate"] == 1.0
    assert metrics["invalid_rate"] == 0.0
    assert metrics["supplies"] == 3
    assert metrics["revisit_rate"] == 3 / 4


def test_outcome_categories_cover_every_outcome() -> None:
    """DD-06: 모든 Outcome이 SUCCESS, Conflict(COLLISION_LOST), Invalid 중 하나다."""
    names = {o.name for o in Outcome}
    assert names == INVALID_OUTCOMES | {"SUCCESS", "COLLISION_LOST"}
    assert not INVALID_OUTCOMES & {"SUCCESS", "COLLISION_LOST"}


def test_policy_error_is_fallback_but_not_invalid() -> None:
    """POLICY_ERROR는 fallback에만 센다. BAD_RETURN(형식 오류)만 invalid에도 센다(DD-06)."""
    events = [
        {
            "tick": 1,
            "agents": [record("a", WAIT, "SUCCESS", (0, 0), (0, 0), fallback="POLICY_ERROR")],
        },
        {"tick": 2, "agents": [record("a", WAIT, "SUCCESS", (0, 0), (0, 0))]},
    ]
    metrics = agent_metrics(events, "a", {"status": "EXHAUSTED", "inventory": 0}, WEIGHTS)

    assert (metrics["fallback_rate"], metrics["invalid_rate"]) == (0.5, 0.0)
    assert metrics["conflict_rate"] is None  # 제출한 MOVE가 없다
    assert metrics["revisit_rate"] == 2 / 3


def test_inventory_without_extraction_scores_zero() -> None:
    """탈출하지 못하면 인벤토리가 있어도 secured_loot·점수가 0이다(PLAN §14.2)."""
    events = [{"tick": 1, "agents": [record("a", COLLECT, "SUCCESS", (0, 0), (0, 0))]}]
    for status in ("EXHAUSTED", "TIMED_OUT"):
        metrics = agent_metrics(events, "a", {"status": status, "inventory": 5}, WEIGHTS)
        assert (metrics["extracted"], metrics["secured_loot"], metrics["score"]) == (0, 0, 0)


def test_no_decisions_gives_empty_rates() -> None:
    metrics = agent_metrics([], "a", {"status": "EXHAUSTED", "inventory": 0}, WEIGHTS)

    assert metrics["decisions"] == 0
    for name in (
        "invalid_rate",
        "conflict_rate",
        "fallback_rate",
        "latency_mean_ns",
        "latency_p50_ns",
        "latency_p95_ns",
        "revisit_rate",
    ):
        assert metrics[name] is None, name


@pytest.mark.parametrize(
    ("latencies", "p50", "p95"),
    [([7], 7, 7), ([2, 1], 1, 2), ([3, 1, 2], 2, 3), (list(range(1, 21)), 10, 19)],
)
def test_nearest_rank_percentiles(latencies: list[int], p50: int, p95: int) -> None:
    events = [
        {"tick": t, "agents": [record("a", WAIT, "SUCCESS", (0, 0), (0, 0), latency=v)]}
        for t, v in enumerate(latencies, start=1)
    ]
    metrics = agent_metrics(events, "a", {"status": "EXHAUSTED", "inventory": 0}, WEIGHTS)

    assert (metrics["latency_p50_ns"], metrics["latency_p95_ns"]) == (p50, p95)


def test_malformed_records_raise() -> None:
    bad = record("a", WAIT, "SUCCESS", (0, 0), (0, 0))
    bad["position_after"] = [0]
    with pytest.raises(ValueError, match="position_after"):
        agent_metrics([{"tick": 1, "agents": [bad]}], "a", {"status": "X", "inventory": 0}, WEIGHTS)
    with pytest.raises(ValueError, match="inventory"):
        agent_metrics([], "a", {"status": "EXTRACTED", "inventory": True}, WEIGHTS)


SUMMARY = {
    "termination_reason": "ALL_INACTIVE",
    "ticks_run": 120,
    "agents": [
        {"agent_id": "agent_01", "policy_id": "random", "status": "EXHAUSTED", "inventory": 3,
         "score": 0},
        {"agent_id": "agent_02", "policy_id": "greedy", "status": "EXTRACTED", "inventory": 6,
         "score": 80},
        {"agent_id": "agent_03", "policy_id": "greedy", "status": "TIMED_OUT", "inventory": 1,
         "score": 0},
    ],
}  # fmt: skip


def test_episode_metrics() -> None:
    """에피소드 집계: 탈출률 1/3, 확정 수집품은 탈출자 것만, team_score는 점수 합."""
    assert episode_values(SUMMARY) == {
        "extraction_rate": Fraction(1, 3),
        "total_secured_loot": 6,
        "team_score": 80,
        "ticks_run": 120,
    }
    metrics = episode_metrics(SUMMARY)
    assert list(metrics) == list(EPISODE_METRICS)
    assert metrics == {
        "extraction_rate": 1 / 3,
        "total_secured_loot": 6,
        "team_score": 80,
        "termination_reason": "ALL_INACTIVE",
        "ticks_run": 120,
    }


@pytest.fixture(scope="module")
def config() -> ScenarioConfig:
    return load_scenario_config(ROOT / "configs" / "resource_race.toml")


def test_recorded_metrics_match_recomputation_from_files(
    config: ScenarioConfig, tmp_path: Path
) -> None:
    """기록기가 쓴 `metrics`와 저장된 events·summary·manifest로 다시 계산한 값이 같다(같은 줄을
    쓰므로 판단 시간까지). Agent 점수는 Runner의 F02 `score()`와 같다."""
    run_dir = tmp_path / "run"
    recorder = RunRecorder(run_dir, record_observations=True)
    result = EpisodeRunner(config, 1000, ["random", "greedy", "greedy"], listeners=[recorder]).run()

    summary = json.loads((run_dir / "summary.json").read_text(encoding="ascii"))
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="ascii"))
    lines = (run_dir / "events.jsonl").read_text(encoding="ascii").splitlines()
    events = [json.loads(line) for line in lines]
    recorded = summary.pop("metrics")

    assert recorded == compute_metrics(events, summary, weights_from_manifest(manifest))
    assert weights_from_manifest(manifest) == config.score
    assert [a["agent_id"] for a in recorded["agents"]] == ["agent_01", "agent_02", "agent_03"]
    assert [a["score"] for a in recorded["agents"]] == [a.score for a in result.agents]
    assert [a["survival_ticks"] for a in recorded["agents"]] == [
        a.survival_ticks for a in result.agents
    ]
    assert recorded["episode"]["team_score"] == sum(a.score for a in result.agents)
    assert recorded["episode"]["ticks_run"] == result.ticks_run
    assert any(a["score"] > 0 for a in recorded["agents"])  # 시드 1000은 탈출자가 있다(README)


def test_recorded_score_uses_scenario_weights(tmp_path: Path) -> None:
    """기록기는 시나리오의 점수 가중치로 계산한다. 기본값(10·20)이 아닌 설정에서도 Runner 점수와
    같다."""
    config = load_scenario_config(
        ROOT / "configs" / "resource_race.toml", {"score.loot": 7, "score.extraction": 3}
    )
    run_dir = tmp_path / "run"
    recorder = RunRecorder(run_dir, record_observations=False)
    result = EpisodeRunner(config, 1000, ["random", "greedy", "greedy"], listeners=[recorder]).run()

    metrics = json.loads((run_dir / "summary.json").read_text(encoding="ascii"))["metrics"]
    scores = [a["score"] for a in metrics["agents"]]
    assert scores == [a.score for a in result.agents]
    extracted = [a for a in result.agents if a.status.name == "EXTRACTED"]
    assert extracted  # 시드 1000은 탈출자가 있다
    assert all(a.score == 7 * a.inventory + 3 for a in extracted)
