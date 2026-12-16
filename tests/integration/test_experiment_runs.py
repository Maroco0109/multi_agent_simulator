"""실험 실행 테스트: F09 T-F09-04·05·06, 실험 디렉터리 충돌, 중단."""

import csv
import json
import math
import os
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import mas_sandbox.cli as cli_module
import mas_sandbox.core.engine as engine_module
import mas_sandbox.runner.experiment as experiment_module
from mas_sandbox.cli import main
from mas_sandbox.core.actions import Action
from mas_sandbox.core.engine import TickResult
from mas_sandbox.core.models import WorldSpec, WorldState
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.runner.experiment import (
    EpisodeOutcome,
    ExperimentRun,
    load_experiment_config,
)
from mas_sandbox.telemetry.metrics import AGENT_METRICS, LATENCY_METRICS, NUMERIC_AGENT_METRICS

ROOT = Path(__file__).resolve().parents[2]
F08_FILES = {"manifest.json", "initial_state.json", "events.jsonl", "summary.json"}
EXPERIMENT_FILES = {
    "experiment_manifest.json",
    "episodes",
    "agents.csv",
    "episodes.csv",
    "summary_by_policy.csv",
    "paired.csv",
}

SMALL = """
[experiment]
name = "small"
scenario = "resource_race"
seeds = { start = 1000, count = 2 }

[experiment.overrides]
"scenario.max_ticks" = 30

[[lineups]]
id = "RRR"
policies = ["random", "random", "random"]

[[lineups]]
id = "RGG"
policies = ["random", "greedy", "greedy"]

[[comparisons]]
a = "RRR"
b = "RGG"
metrics = ["team_score", "extraction_rate", "ticks_run"]
"""


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="ascii"))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def run_cli(tmp_path: Path, out: Path, text: str = SMALL) -> tuple[int, Path | None]:
    config = tmp_path / "small.toml"
    config.write_text(text, encoding="utf-8")
    code = main(["experiment", "--config", str(config), "--out", str(out)])
    dirs = list(out.iterdir()) if out.exists() else []
    return code, dirs[0] if dirs else None


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)  # experiment.scenario는 현재 디렉터리의 configs/<ID>.toml


def test_small_experiment(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """T-F09-04: 시드 2개 × (RRR, RGG), max_ticks 30 → 에피소드 2 + 6 = 8개, agents.csv 24줄,
    모든 에피소드 디렉터리에 F08 파일 4개."""
    code, exp_dir = run_cli(tmp_path, tmp_path / "runs")

    assert code == 0
    assert exp_dir is not None and exp_dir.name.startswith("exp_small_")
    assert {p.name for p in exp_dir.iterdir()} == EXPERIMENT_FILES
    episode_dirs = sorted((exp_dir / "episodes").iterdir())
    assert [d.name for d in episode_dirs] == sorted(
        ["RRR-r0-s1000", "RRR-r0-s1001"]
        + [f"RGG-r{r}-s{s}" for r in range(3) for s in (1000, 1001)]
    )
    for episode_dir in episode_dirs:
        assert {p.name for p in episode_dir.iterdir()} == F08_FILES
        manifest = read_json(episode_dir / "manifest.json")
        assert manifest["status"] == "completed"
        assert manifest["scenario"]["scenario"]["max_ticks"] == 30  # 덮어쓰기 적용
        assert manifest["record_observations"] is False
        lineup = [entry["policy_id"] for entry in manifest["lineup"]]
        assert (
            lineup
            == {
                "RRR": ["random"] * 3,
                "RGG-r0": ["random", "greedy", "greedy"],
                "RGG-r1": ["greedy", "greedy", "random"],
                "RGG-r2": ["greedy", "random", "greedy"],
            }[episode_dir.name[:3] if episode_dir.name.startswith("RRR") else episode_dir.name[:6]]
        )
        assert read_json(episode_dir / "summary.json")["ticks_run"] <= 30

    agents = read_csv(exp_dir / "agents.csv")
    assert len(agents) == 24
    assert list(agents[0]) == [
        "experiment",
        "lineup",
        "rotation",
        "seed",
        "seat",
        "agent_id",
        "policy_id",
        *AGENT_METRICS,
    ]
    rgg_r1 = [row for row in agents if (row["lineup"], row["rotation"]) == ("RGG", "1")]
    assert [(row["seat"], row["agent_id"], row["policy_id"]) for row in rgg_r1[:3]] == [
        ("1", "agent_01", "greedy"),
        ("2", "agent_02", "greedy"),
        ("3", "agent_03", "random"),
    ]
    # CSV 값은 그 에피소드 summary.json의 metrics와 같다.
    summary = read_json(exp_dir / "episodes" / "RGG-r1-s1000" / "summary.json")
    first = next(row for row in agents if row["lineup"] == "RGG" and row["seed"] == "1000")
    assert first["rotation"] == "0"
    rows_r1 = [r for r in rgg_r1 if r["seed"] == "1000"]
    assert [int(r["score"]) for r in rows_r1] == [a["score"] for a in summary["agents"]]
    assert [r["final_status"] for r in rows_r1] == [a["status"] for a in summary["agents"]]

    episodes = read_csv(exp_dir / "episodes.csv")
    assert len(episodes) == 8
    assert {row["status"] for row in episodes} == {"completed"}

    summary_rows = read_csv(exp_dir / "summary_by_policy.csv")
    groups = [("RRR", "random"), ("RGG", "random"), ("RGG", "greedy")]
    assert len(summary_rows) == len(groups) * len(NUMERIC_AGENT_METRICS)
    score = {(r["lineup"], r["policy_id"]): r for r in summary_rows if r["metric"] == "score"}
    assert list(score) == groups
    assert score[("RRR", "random")]["n"] == "6"  # 2 시드 × Agent 3
    assert score[("RGG", "random")]["n"] == "6"  # 2 시드 × 회전 3 × 1
    assert score[("RGG", "greedy")]["n"] == "12"

    paired = read_csv(exp_dir / "paired.csv")
    assert [row["metric"] for row in paired] == ["team_score", "extraction_rate", "ticks_run"]
    assert {row["n"] for row in paired} == {"2"}  # 시드 2개, RGG는 회전 평균
    ticks = paired[2]
    rrr = [int(r["ticks_run"]) for r in episodes if r["lineup"] == "RRR"]
    rgg = [[int(r["ticks_run"]) for r in episodes if r["lineup"] == "RGG" and r["seed"] == s]
           for s in ("1000", "1001")]  # fmt: skip
    diffs = [sum(rgg[i]) / 3 - rrr[i] for i in range(2)]
    assert float(ticks["mean_diff"]) == pytest.approx(sum(diffs) / 2)

    manifest = read_json(exp_dir / "experiment_manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["error"] is None
    assert [e["status"] for e in manifest["episodes"]] == ["completed"] * 8
    assert manifest["experiment"]["overrides"] == {"scenario.max_ticks": 30}
    assert manifest["scenario"]["scenario"]["max_ticks"] == 30

    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("[1/8] RRR-r0-s1000 완료 · Tick ")
    assert "실험 small · 에피소드 8개 · 완료 8 · 실패 0" in out
    assert any(line.startswith("비교 RGG − RRR team_score: 차이 평균 ") for line in out)
    assert out[-1] == f"기록 {exp_dir}"


def _without(rows: list[dict[str, str]], columns: tuple[str, ...]) -> list[dict[str, str]]:
    return [{k: v for k, v in row.items() if k not in columns} for row in rows]


FULL = SMALL.replace('"scenario.max_ticks" = 30\n', "").replace("count = 2", "count = 4")
"""시드 1000~1003, 200 Tick. 시드 1000·1003에서 Greedy가 탈출해 점수와 회전별 차이가 생긴다."""


def experiment_in_subprocess(tmp_path: Path, out: Path, hash_seed: str) -> Path:
    config = tmp_path / "full.toml"
    config.write_text(FULL, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "mas_sandbox", "experiment", "--config", str(config)]
        + ["--out", str(out)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        cwd=ROOT,
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
    )
    assert result.returncode == 0, result.stderr
    (exp_dir,) = out.iterdir()
    return exp_dir


def test_aggregates_are_deterministic(tmp_path: Path) -> None:
    """T-F09-05: 같은 실험을 두 번(서로 다른 프로세스·`PYTHONHASHSEED`) → agents.csv·
    summary_by_policy.csv가 latency를 빼면 같다. episodes.csv·paired.csv는 판단 시간이 없어 바이트
    단위로 같다."""
    first = experiment_in_subprocess(tmp_path, tmp_path / "a", "0")
    second = experiment_in_subprocess(tmp_path, tmp_path / "b", "12345")

    agents = [read_csv(d / "agents.csv") for d in (first, second)]
    assert agents[0] != agents[1]  # 판단 시간이 실제로 다르다(같으면 아래 비교가 약해진다)
    assert _without(agents[0], LATENCY_METRICS) == _without(agents[1], LATENCY_METRICS)
    assert {row["score"] for row in agents[0]} != {"0"}  # 점수가 모두 0이면 비교가 약하다

    summaries = [read_csv(d / "summary_by_policy.csv") for d in (first, second)]
    stable = [[r for r in rows if r["metric"] not in LATENCY_METRICS] for rows in summaries]
    assert stable[0] == stable[1]
    assert len(stable[0]) == 3 * (len(NUMERIC_AGENT_METRICS) - len(LATENCY_METRICS))

    for name in ("episodes.csv", "paired.csv"):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_paired_matches_episodes_csv(tmp_path: Path) -> None:
    """실제 실행의 `paired.csv`를 `episodes.csv`에서 따로 계산한 값과 맞춘다(RGG는 회전 평균)."""
    code, exp_dir = run_cli(tmp_path, tmp_path / "runs", FULL)
    assert code == 0 and exp_dir is not None
    episodes = read_csv(exp_dir / "episodes.csv")
    paired = {row["metric"]: row for row in read_csv(exp_dir / "paired.csv")}

    for metric in ("team_score", "ticks_run"):
        diffs = []
        for seed in ("1000", "1001", "1002", "1003"):
            a = [int(r[metric]) for r in episodes if (r["lineup"], r["seed"]) == ("RRR", seed)]
            b = [int(r[metric]) for r in episodes if (r["lineup"], r["seed"]) == ("RGG", seed)]
            assert (len(a), len(b)) == (1, 3)
            diffs.append(sum(b) / 3 - a[0])
        row = paired[metric]
        assert row["n"] == "4"
        assert float(row["mean_diff"]) == pytest.approx(sum(diffs) / 4)
        mean = sum(diffs) / 4
        std = math.sqrt(sum((d - mean) ** 2 for d in diffs) / 3)
        assert float(row["std_diff"]) == pytest.approx(std)
        counts = (sum(d > 0 for d in diffs), sum(d == 0 for d in diffs), sum(d < 0 for d in diffs))
        assert (int(row["b_greater"]), int(row["ties"]), int(row["b_less"])) == counts
    assert float(paired["team_score"]["mean_diff"]) != 0  # 시드 1000·1003에서 차이가 난다


def test_failed_episode_is_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-F09-06: 시드 1001의 에피소드에서만 `engine.step`이 Tick 3에 예외 → 그 에피소드만 failed,
    나머지 완료, 종료 코드 1. 실패한 에피소드는 F08 실패 기록을 남기고 집계에서 빠진다."""
    original = engine_module.step
    target = derive_seed(1001, "collision")

    def failing(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
        if spec.collision_seed == target and state.tick == 2:
            raise RuntimeError("boom")
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing)
    code, exp_dir = run_cli(tmp_path, tmp_path / "runs")

    assert code == 1
    assert exp_dir is not None
    failed = {"RRR-r0-s1001", "RGG-r0-s1001", "RGG-r1-s1001", "RGG-r2-s1001"}
    manifest = read_json(exp_dir / "experiment_manifest.json")
    assert manifest["status"] == "failed"
    statuses = {e["episode_id"]: e["status"] for e in manifest["episodes"]}
    assert {k for k, v in statuses.items() if v == "failed"} == failed
    assert {k for k, v in statuses.items() if v == "completed"} == {
        "RRR-r0-s1000",
        "RGG-r0-s1000",
        "RGG-r1-s1000",
        "RGG-r2-s1000",
    }
    errors = {e["episode_id"]: e["error"] for e in manifest["episodes"]}
    assert errors["RGG-r1-s1001"] == {"type": "RuntimeError", "message": "boom"}
    assert errors["RGG-r1-s1000"] is None

    episode = exp_dir / "episodes" / "RGG-r1-s1001"
    assert read_json(episode / "manifest.json")["status"] == "failed"
    assert read_json(episode / "summary.json")["last_tick"] == 2
    assert len((episode / "events.jsonl").read_text(encoding="ascii").splitlines()) == 2

    agents = read_csv(exp_dir / "agents.csv")
    assert len(agents) == 4 * 3
    assert {row["seed"] for row in agents} == {"1000"}
    episodes = {row["episode"]: row for row in read_csv(exp_dir / "episodes.csv")}
    assert episodes["RRR-r0-s1001"]["status"] == "failed"
    assert episodes["RRR-r0-s1001"]["team_score"] == ""
    assert {row["n"] for row in read_csv(exp_dir / "paired.csv")} == {"1"}  # 시드 1001은 빠진다

    captured = capsys.readouterr()
    assert "실패 · RuntimeError: boom" in captured.out
    assert "실험 small · 에피소드 8개 · 완료 4 · 실패 4" in captured.out
    for episode_id in failed:
        assert f"실패한 에피소드 {episode_id}: RuntimeError: boom" in captured.err


def test_partial_rotation_failure_drops_seed_from_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """회전 3개 중 하나만 실패해도 그 시드는 짝에서 빠진다(회전 평균이 치우치지 않게)."""
    original = engine_module.step
    target = derive_seed(1000, "collision")
    calls = {"episodes": 0}

    def failing(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
        if state.tick == 0 and spec.collision_seed == target:
            calls["episodes"] += 1
            # 시드 1000의 에피소드는 RRR, RGG-r0, RGG-r1, RGG-r2 순이다. RGG-r1만 실패시킨다.
            if calls["episodes"] == 3:
                raise RuntimeError("only r1")
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing)
    code, exp_dir = run_cli(tmp_path, tmp_path / "runs")

    assert code == 1
    assert exp_dir is not None
    episodes = {row["episode"]: row["status"] for row in read_csv(exp_dir / "episodes.csv")}
    assert [k for k, v in episodes.items() if v == "failed"] == ["RGG-r1-s1000"]
    assert {row["n"] for row in read_csv(exp_dir / "paired.csv")} == {"1"}


def test_existing_experiment_dir_exit_code_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """같은 실험 디렉터리가 있으면 종료 코드 2이고 기존 내용은 그대로다(DD-22)."""
    now = datetime(2026, 12, 16, 3, 4, 5, tzinfo=UTC)
    monkeypatch.setattr(cli_module, "_now", lambda: now)
    out = tmp_path / "runs"
    existing = out / "exp_small_20261216-030405"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("x", encoding="utf-8")

    code, _ = run_cli(tmp_path, out)

    assert code == 2
    assert [p.name for p in existing.iterdir()] == ["keep.txt"]
    assert "실험 디렉터리가 이미 있다" in capsys.readouterr().err


def test_interrupt_marks_manifest_aborted(tmp_path: Path) -> None:
    """Ctrl-C(BaseException)는 실험을 멈추고 manifest를 `aborted`로 바꾼 뒤 다시 던진다."""
    config_path = tmp_path / "small.toml"
    config_path.write_text(SMALL, encoding="utf-8")
    config = load_experiment_config(config_path, ROOT / "configs")

    def stop(index: int, outcome: EpisodeOutcome) -> None:
        if index == 1:
            raise KeyboardInterrupt

    run = ExperimentRun(config, tmp_path / "exp", on_episode=stop)
    with pytest.raises(KeyboardInterrupt):
        run.run()

    manifest = read_json(tmp_path / "exp" / "experiment_manifest.json")
    assert manifest["status"] == "aborted"
    assert manifest["error"]["type"] == "KeyboardInterrupt"
    statuses = [e["status"] for e in manifest["episodes"]]
    assert statuses == ["completed", "completed"] + ["pending"] * 6
    assert not (tmp_path / "exp" / "agents.csv").exists()


def test_interrupt_during_episode_marks_it_aborted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """에피소드 진행 중 Ctrl-C면 그 에피소드는 manifest에서 `aborted`(자기 기록은 F08 `failed`)."""
    original = engine_module.step
    target = derive_seed(1001, "collision")

    def interrupt(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
        if spec.collision_seed == target and state.tick == 5:
            raise KeyboardInterrupt
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", interrupt)
    config_path = tmp_path / "small.toml"
    config_path.write_text(SMALL, encoding="utf-8")
    config = load_experiment_config(config_path, ROOT / "configs")
    run = ExperimentRun(config, tmp_path / "exp")
    with pytest.raises(KeyboardInterrupt):
        run.run()

    manifest = read_json(tmp_path / "exp" / "experiment_manifest.json")
    assert manifest["status"] == "aborted"
    statuses = [(e["episode_id"], e["status"]) for e in manifest["episodes"][:3]]
    assert statuses == [
        ("RRR-r0-s1000", "completed"),
        ("RRR-r0-s1001", "aborted"),
        ("RGG-r0-s1000", "pending"),
    ]
    assert manifest["episodes"][1]["error"]["type"] == "KeyboardInterrupt"
    episode = tmp_path / "exp" / "episodes" / "RRR-r0-s1001"
    assert read_json(episode / "manifest.json")["status"] == "failed"
    with pytest.raises(RuntimeError, match="이미 실행한 실험"):
        run.run()


def test_start_failure_removes_new_experiment_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """manifest 쓰기가 실패하면 방금 만든 실험 디렉터리를 지운다(반쪽 실험을 남기지 않게)."""

    def failing(path: Path, document: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(experiment_module, "_write_document", failing)
    config_path = tmp_path / "small.toml"
    config_path.write_text(SMALL, encoding="utf-8")
    config = load_experiment_config(config_path, ROOT / "configs")

    with pytest.raises(OSError, match="No space"):
        ExperimentRun(config, tmp_path / "out" / "exp").start()
    assert list((tmp_path / "out").iterdir()) == []
