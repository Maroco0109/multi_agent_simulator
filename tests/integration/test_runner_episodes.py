"""F07 인수 테스트 T-F07-04(재현), T-F07-05(30시드 완주), T-F07-08(성능). 초안 맵 기본 설정."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mas_sandbox.core.models import AgentStatus
from mas_sandbox.runner import EpisodeResult, EpisodeRunner
from mas_sandbox.scenarios.config import load_scenario_config

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"
NAMES = {"R": "random", "G": "greedy"}


def run(seed: int, lineup: str, overrides: dict[str, object] | None = None) -> EpisodeResult:
    config = load_scenario_config(CONFIG, overrides)
    return EpisodeRunner(config, seed, [NAMES[c] for c in lineup]).run()


def fingerprint(result: EpisodeResult) -> dict[str, object]:
    return {
        "checksums": list(result.checksums),
        "scores": [a.score for a in result.agents],
        "statuses": [a.status.name for a in result.agents],
        "reason": result.termination_reason,
    }


# T-F07-04 재현 ------------------------------------------------------------------

SCRIPT = r"""
import json
import sys
from pathlib import Path

from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import load_scenario_config

config = load_scenario_config(Path(sys.argv[1]))
result = EpisodeRunner(config, 42, ["greedy", "greedy", "random"]).run()
print(json.dumps({
    "probe_hash": hash("agent_01"),
    "checksums": list(result.checksums),
    "scores": [a.score for a in result.agents],
    "statuses": [a.status.name for a in result.agents],
    "reason": result.termination_reason,
}))
"""


def run_in_subprocess(hash_seed: str) -> dict[str, object]:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    completed = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(CONFIG)],
        capture_output=True,
        text=True,
        check=True,
        env=env,
        timeout=60,
    )
    data: dict[str, object] = json.loads(completed.stdout)
    return data


def test_same_seed_and_lineup_reproduce_checksums_and_scores() -> None:
    """T-F07-04: 시드 42, greedy,greedy,random 두 번 → Tick별 체크섬 열과 점수가 같다."""
    first = fingerprint(run(42, "GGR"))
    second = fingerprint(run(42, "GGR"))

    assert first == second
    assert len(first["checksums"]) > 1  # type: ignore[arg-type]
    # 빈 통과가 아니도록: 시드나 좌석 배치가 바뀌면 체크섬 열도 바뀐다.
    assert fingerprint(run(43, "GGR"))["checksums"] != first["checksums"]
    assert fingerprint(run(42, "RGG"))["checksums"] != first["checksums"]


def test_reproduction_across_hash_seeds_in_subprocesses() -> None:
    """T-F07-04: PYTHONHASHSEED가 다른 하위 프로세스 2개에서도 같은 체크섬 열과 점수(DD-14)."""
    a = run_in_subprocess("0")
    b = run_in_subprocess("1")

    # 두 프로세스의 문자열 해시가 실제로 달랐다(설정이 먹혔다).
    assert a.pop("probe_hash") != b.pop("probe_hash")
    assert a == b
    assert a == fingerprint(run(42, "GGR"))


# T-F07-05 30시드 완주 -------------------------------------------------------------


@pytest.mark.parametrize("lineup", ["RRR", "GGG", "RGG"])
def test_thirty_seeds_run_to_completion(lineup: str) -> None:
    """T-F07-05: 시드 1000~1029 → 예외 없이 끝나고, 마지막 Tick ≤ max_ticks, 모든 Agent 비활성."""
    statuses: list[AgentStatus] = []
    for seed in range(1000, 1030):
        result = run(seed, lineup)
        assert result.ticks_run <= 200
        assert len(result.checksums) == result.ticks_run
        assert all(a.status is not AgentStatus.ACTIVE for a in result.agents), seed
        statuses.extend(a.status for a in result.agents)

    assert len(statuses) == 90
    if "G" in lineup:
        # 빈 통과가 아니도록: Greedy가 있는 배치에서는 탈출이 실제로 일어난다.
        assert AgentStatus.EXTRACTED in statuses


# T-F07-08 성능 --------------------------------------------------------------------


def test_headless_three_agents_two_hundred_ticks_is_fast() -> None:
    """T-F07-08: 에너지 1000(소진 없음), max_ticks 200, random×3 1회 → 5초 안에 끝난다.

    5초는 느린 CI용 상한이다. PLAN §14.3의 1초 목표 대비 실측값은 PROGRESS.md에 기록한다.
    """
    overrides: dict[str, object] = {
        "energy.initial": 1000,
        "energy.max": 1000,
        "scenario.max_ticks": 200,
    }
    config = load_scenario_config(CONFIG, overrides)
    runner = EpisodeRunner(config, 42, ["random", "random", "random"])

    start = time.perf_counter()
    result = runner.run()
    elapsed = time.perf_counter() - start

    assert elapsed < 5.0, f"{result.ticks_run} Tick에 {elapsed:.3f}초"
    # 에너지가 넉넉해 Random 셋이 우연히 모두 탈출하지 않는 한 200 Tick을 다 쓴다.
    assert result.ticks_run == 200
    print(f"T-F07-08: {result.ticks_run} Tick, {elapsed * 1000:.1f} ms")
