"""F10 검증을 여러 실행에 적용한다: 시드 × 정책 배치, 실험(F09) 에피소드, 다른 프로세스의 CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.runner.experiment import load_experiment_config, run_experiment
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.telemetry import RunRecorder
from mas_sandbox.telemetry.replay import load_run, verify_run

ROOT = Path(__file__).resolve().parents[2]
LINEUPS = {
    "RRR": ["random"] * 3,
    "GGG": ["greedy"] * 3,
    "RGG": ["random", "greedy", "greedy"],
}

SMALL = """
[experiment]
name = "replay"
scenario = "resource_race"
seeds = { start = 1000, count = 2 }

[experiment.overrides]
"scenario.max_ticks" = 60

[[lineups]]
id = "RGG"
policies = ["random", "greedy", "greedy"]
"""


def test_every_recorded_episode_verifies(tmp_path: Path) -> None:
    """시드 10개 × RRR·GGG·RGG를 관측 없이 기록하면 모든 기록이 검증을 통과한다."""
    config = load_scenario_config(ROOT / "configs" / "resource_race.toml")
    ticks = 0
    for seed in range(1000, 1010):
        for lineup_id, lineup in LINEUPS.items():
            run_dir = tmp_path / f"{lineup_id}-s{seed}"
            recorder = RunRecorder(run_dir, record_observations=False)
            result = EpisodeRunner(config, seed, lineup, listeners=[recorder]).run()
            report = verify_run(load_run(run_dir))
            assert report.ok, (run_dir.name, report)
            assert report.ticks_checked == result.ticks_run
            ticks += result.ticks_run
    assert ticks > 30 * 100  # 에피소드가 실제로 길게 돌았다(손으로 본 값: 약 4,000 Tick)


def test_experiment_episodes_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """실험(F09)의 에피소드 디렉터리도 단일 실행과 같은 기록이라 그대로 검증된다. F12는 모든
    에피소드를 이렇게 검증한다."""
    monkeypatch.chdir(ROOT)
    path = tmp_path / "small.toml"
    path.write_text(SMALL, encoding="utf-8")
    result = run_experiment(load_experiment_config(path, Path("configs")), tmp_path / "exp")
    assert not result.failed

    episode_dirs = sorted((tmp_path / "exp" / "episodes").iterdir())
    assert len(episode_dirs) == 6  # 시드 2개 × 회전 3
    for episode_dir in episode_dirs:
        run = load_run(episode_dir)
        assert run.summary is not None and "metrics" in run.summary
        assert verify_run(run).ok, episode_dir.name


def run_module(*args: str, hash_seed: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mas_sandbox", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        cwd=ROOT,
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
    )


@pytest.mark.parametrize(
    ("seed", "policies"),
    [("7", "greedy,random,greedy"), ("42", "greedy,frontier_memory_greedy,planner")],
)
def test_cli_replay_in_another_process(tmp_path: Path, seed: str, policies: str) -> None:
    """T-F10-08을 프로세스 종료 코드로: 정상 0, 변조 1, 없는 디렉터리 2. 기록과 검증은 서로 다른
    `PYTHONHASHSEED` 프로세스에서 한다(체크섬이 해시 순서에 기대지 않는다)."""
    recorded = run_module(
        "run",
        *("--scenario", "resource_race", "--seed", seed, "--policies", policies),
        *("--out", str(tmp_path / "out")),
        hash_seed="0",
    )
    assert recorded.returncode == 0, recorded.stderr
    (run_dir,) = (tmp_path / "out").iterdir()

    ok = run_module("replay", str(run_dir), hash_seed="12345")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    summary = json.loads((run_dir / "summary.json").read_text(encoding="ascii"))
    final = summary["final_checksum"]
    if seed == "42":
        # Pin the README example independently of the freshly generated replay.
        assert summary["ticks_run"] == 160
        assert [agent["score"] for agent in summary["agents"]] == [0, 70, 0]
        assert final == "58e65c96bd74551643c03ba291f92ee598b2c5a2648480b62cbfb2ae6eaf8200"
    assert f"최종 체크섬 {final}" in ok.stdout

    events = run_dir / "events.jsonl"
    lines = events.read_text(encoding="ascii").splitlines()
    line = json.loads(lines[1])
    line["checksum"] = "0" * 64
    lines[1] = json.dumps(line, separators=(",", ":"))
    events.write_text("\n".join(lines) + "\n", encoding="ascii")
    tampered = run_module("replay", str(run_dir), hash_seed="12345")
    assert tampered.returncode == 1
    assert "첫 불일치 tick 2 · 다른 필드 checksum" in tampered.stdout

    missing = run_module("replay", str(tmp_path / "nope"), hash_seed="0")
    assert missing.returncode == 2
    assert "실행 기록 디렉터리가 없다" in missing.stderr
