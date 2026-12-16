"""집계 테스트: 손으로 만든 에피소드 결과로 `paired.csv`·`summary_by_policy.csv` 값을 확인한다.

실제 실행은 짧은 에피소드에서 점수가 모두 0이라 집계 식의 방향·평균·표준편차를 가리지 못한다.
여기서는 기대값을 손으로 계산한 숫자로 비교한다.
"""

import csv
import math
from pathlib import Path
from typing import Any

import pytest

from mas_sandbox.runner.experiment import (
    EpisodeOutcome,
    EpisodePlan,
    ExperimentConfig,
    load_experiment_config,
    plan_episodes,
    write_aggregates,
)
from mas_sandbox.scenarios.config import ScoreWeights
from mas_sandbox.telemetry.metrics import compute_metrics

ROOT = Path(__file__).resolve().parents[2]
WEIGHTS = ScoreWeights(loot=10, extraction=20)

CONFIG = """
[experiment]
name = "agg"
scenario = "resource_race"
seeds = { start = 7, count = 4 }
rotate_seats = ROTATE

[[lineups]]
id = "RRR"
policies = ["random", "random", "random"]

[[lineups]]
id = "RGG"
policies = ["random", "greedy", "greedy"]

[[comparisons]]
a = "RRR"
b = "RGG"
metrics = ["team_score", "extraction_rate"]
"""

# 시드별 에피소드의 team_score. 점수는 좌석 1 Agent 혼자 얻는다(0이면 아무도 탈출하지 않음).
RRR_SCORES = {7: 0, 8: 20, 9: 20, 10: 20}
RGG_SCORES = {7: [0, 30, 60], 8: [0, 0, 0], 9: [20, 30, 40], 10: [20, 20, 20]}  # 회전 0, 1, 2


def load(tmp_path: Path, rotate: bool) -> ExperimentConfig:
    path = tmp_path / "agg.toml"
    path.write_text(CONFIG.replace("ROTATE", "true" if rotate else "false"), encoding="utf-8")
    return load_experiment_config(path, ROOT / "configs")


def outcome(plan: EpisodePlan, team_score: int) -> EpisodeOutcome:
    """좌석 1이 `team_score`점으로 탈출(점수 = 10 × 인벤토리 + 20)하고 나머지는 소진한 에피소드."""
    agents: list[dict[str, Any]] = []
    for seat, policy_id in enumerate(plan.policies, start=1):
        score = team_score if seat == 1 else 0
        agents.append(
            {
                "agent_id": f"agent_0{seat}",
                "policy_id": policy_id,
                "status": "EXTRACTED" if score else "EXHAUSTED",
                "inventory": (score - 20) // 10 if score else 0,
                "score": score,
                "survival_ticks": 100,
            }
        )
    summary: dict[str, Any] = {"termination_reason": "ALL_INACTIVE", "ticks_run": 100}
    summary["agents"] = agents
    summary["metrics"] = compute_metrics([], summary, WEIGHTS)
    return EpisodeOutcome(plan, "completed", summary, None)


def outcomes(config: ExperimentConfig) -> list[EpisodeOutcome]:
    result = []
    for plan in plan_episodes(config):
        score = (
            RRR_SCORES[plan.seed] if plan.lineup == "RRR" else RGG_SCORES[plan.seed][plan.rotation]
        )
        result.append(outcome(plan, score))
    return result


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_paired_uses_rotation_means_and_b_minus_a(tmp_path: Path) -> None:
    """시드별 RGG 회전 평균 30, 0, 30, 20 − RRR 0, 20, 20, 20 = 차이 +30, −20, +10, 0."""
    config = load(tmp_path, rotate=True)
    write_aggregates(tmp_path, config, outcomes(config))
    rows = {row["metric"]: row for row in read_csv(tmp_path / "paired.csv")}

    team = rows["team_score"]
    assert (team["a"], team["b"], team["n"]) == ("RRR", "RGG", "4")
    assert float(team["mean_a"]) == 15.0
    assert float(team["mean_b"]) == 20.0
    assert float(team["mean_diff"]) == 5.0
    # 편차 25, −25, 5, −5 → 제곱합 1300 / (4 − 1)
    assert float(team["std_diff"]) == pytest.approx(math.sqrt(1300 / 3), rel=1e-12)
    assert (team["b_greater"], team["ties"], team["b_less"]) == ("2", "1", "1")
    assert float(team["sign_test_p"]) == 1.0  # 2 × (C(3,0) + C(3,1)) / 2^3 = 1

    # 탈출률: RGG 시드 7은 회전 중 2개에서 1/3 → 평균 2/9, RRR 시드 7은 0
    rate = rows["extraction_rate"]
    assert float(rate["mean_b"]) == (2 / 9 + 0 + 1 / 3 + 1 / 3) / 4
    assert (rate["b_greater"], rate["ties"], rate["b_less"]) == ("1", "2", "1")


def test_summary_by_policy_statistics(tmp_path: Path) -> None:
    """RRR random 점수 12개(20 세 개, 0 아홉 개): n 12, 평균 5, 표본 표준편차 √(900/11),
    중앙값 0."""
    config = load(tmp_path, rotate=True)
    write_aggregates(tmp_path, config, outcomes(config))
    rows = {
        (row["lineup"], row["policy_id"], row["metric"]): row
        for row in read_csv(tmp_path / "summary_by_policy.csv")
    }

    score = rows[("RRR", "random", "score")]
    assert score["n"] == "12"
    assert float(score["mean"]) == 5.0
    # 3 × 15² + 9 × 5² = 900. statistics.stdev와 sqrt의 마지막 자리 반올림만 다를 수 있다.
    assert float(score["std"]) == pytest.approx(math.sqrt(900 / 11), rel=1e-12)
    assert float(score["median"]) == 0.0
    assert (score["min"], score["max"]) == ("0", "20")

    # RGG의 random은 회전 0에서만 좌석 1이다.
    # 시드 7~10의 회전 0 점수 0, 0, 20, 20과 회전 1·2의 0 여덟 개
    random_score = rows[("RGG", "random", "score")]
    assert (random_score["n"], float(random_score["mean"])) == ("12", 40 / 12)
    greedy_score = rows[("RGG", "greedy", "score")]
    assert (greedy_score["n"], greedy_score["max"]) == ("24", "60")
    assert float(greedy_score["mean"]) == (30 + 60 + 0 + 30 + 40 + 20 + 20) / 24
    # 결정이 0번인 Agent의 비율 지표는 빈 값이라 n이 0이고 나머지는 빈 칸이다.
    empty = rows[("RRR", "random", "invalid_rate")]
    assert (empty["n"], empty["mean"], empty["std"]) == ("0", "", "")


def test_agents_and_episodes_rows(tmp_path: Path) -> None:
    config = load(tmp_path, rotate=True)
    write_aggregates(tmp_path, config, outcomes(config))

    agents = read_csv(tmp_path / "agents.csv")
    assert len(agents) == (4 + 12) * 3
    row = next(r for r in agents if (r["lineup"], r["rotation"], r["seed"]) == ("RGG", "2", "7"))
    assert (row["seat"], row["agent_id"], row["policy_id"], row["score"]) == (
        "1",
        "agent_01",
        "greedy",
        "60",
    )
    episodes = read_csv(tmp_path / "episodes.csv")
    assert [r["episode"] for r in episodes[:3]] == ["RRR-r0-s7", "RRR-r0-s8", "RRR-r0-s9"]
    assert episodes[4]["policies"] == "random,greedy,greedy"
    assert episodes[5]["team_score"] == "30"  # RGG-r1-s7


def test_paired_without_rotation(tmp_path: Path) -> None:
    """`rotate_seats = false`면 RGG도 시드마다 에피소드 하나이고 그대로 짝짓는다."""
    config = load(tmp_path, rotate=False)
    assert len(plan_episodes(config)) == 8
    write_aggregates(tmp_path, config, outcomes(config))
    team = next(r for r in read_csv(tmp_path / "paired.csv") if r["metric"] == "team_score")

    # 회전 0만: RGG 0, 0, 20, 20 − RRR 0, 20, 20, 20 = 0, −20, 0, 0
    assert team["n"] == "4"
    assert float(team["mean_diff"]) == -5.0
    assert (team["b_greater"], team["ties"], team["b_less"]) == ("0", "3", "1")


def test_failed_outcomes_are_listed_but_not_aggregated(tmp_path: Path) -> None:
    config = load(tmp_path, rotate=True)
    results = outcomes(config)
    plan = results[0].plan  # RRR-r0-s7
    results[0] = EpisodeOutcome(plan, "failed", None, {"type": "RuntimeError", "message": "x"})
    write_aggregates(tmp_path, config, results)

    episodes = read_csv(tmp_path / "episodes.csv")
    assert (episodes[0]["status"], episodes[0]["team_score"]) == ("failed", "")
    assert len(read_csv(tmp_path / "agents.csv")) == (3 + 12) * 3
    team = next(r for r in read_csv(tmp_path / "paired.csv") if r["metric"] == "team_score")
    assert team["n"] == "3"  # 시드 7은 RRR 쪽이 실패해 빠진다
