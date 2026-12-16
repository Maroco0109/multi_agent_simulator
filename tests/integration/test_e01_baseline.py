"""E01 기준선 실험(F12): 재현성(T-F12-01), 문서와 CSV 대조(T-F12-02), 전 에피소드 검증.

`docs/EXPERIMENTS.md`의 표는 저장소에 없는 `runs/`에서 나왔으므로, 실험을 다시 돌린 CSV에서
값을 따로 계산해 문서에 적힌 자릿수로 비교한다. 정책·엔진·설정을 바꿔 이 테스트가 실패하면 E01을
다시 돌려 문서를 고친다.
"""

import csv
import json
import os
import re
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from mas_sandbox.runner.experiment import load_experiment_config
from mas_sandbox.telemetry.metrics import LATENCY_METRICS
from mas_sandbox.telemetry.replay import load_run, verify_run

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "configs/experiments/e01_baseline.toml"
COMMAND = f"uv run python -m mas_sandbox experiment --config {CONFIG}"

Rows = list[dict[str, str]]


def read_csv(path: Path) -> Rows:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def e01_runs(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """같은 설정을 `PYTHONHASHSEED`가 다른 프로세스 두 개에서 한 번씩 실행한다."""
    dirs = []
    for hash_seed in ("0", "12345"):
        out = tmp_path_factory.mktemp("e01")
        result = subprocess.run(
            [sys.executable, "-m", "mas_sandbox", "experiment", "--config", CONFIG]
            + ["--out", str(out)],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
            cwd=ROOT,
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
        )
        assert result.returncode == 0, result.stderr
        (exp_dir,) = out.iterdir()
        dirs.append(exp_dir)
    return dirs[0], dirs[1]


def seed_values(episodes: Rows, lineup: str, metric: str) -> list[float]:
    """시드별 값. 회전이 여러 개면 그 시드의 회전 평균(분석 단위)."""
    by_seed: dict[int, list[float]] = {}
    for row in episodes:
        if row["lineup"] == lineup:
            by_seed.setdefault(int(row["seed"]), []).append(float(row[metric]))
    return [statistics.fmean(by_seed[seed]) for seed in sorted(by_seed)]


def e01_section() -> str:
    text = (ROOT / "docs" / "EXPERIMENTS.md").read_text(encoding="utf-8")
    return text.split("\n## E01", 1)[1].split("\n## ", 1)[0]


def doc_table(heading: str) -> dict[tuple[str, ...], list[str]]:
    """EXPERIMENTS.md의 `### <heading>...` 절에 있는 첫 표. 키는 첫 칸(들)이다."""
    section = e01_section().split(f"\n### {heading}", 1)[1].split("\n### ", 1)[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    rows = [[c.strip().strip("`") for c in line.strip("|").split("|")] for line in lines[2:]]
    keys = 2 if heading == "보조 결과" else 1
    return {tuple(row[:keys]): row[keys:] for row in rows}


def assert_shown(shown: str, actual: float) -> None:
    """문서의 숫자가 실제 값을 그 자릿수(둘째 자리 이상)로 반올림한 것과 같다."""
    digits = len(shown.partition(".")[2])
    assert digits >= 2, shown
    assert float(shown) == pytest.approx(round(actual, digits), abs=1e-9), (shown, actual)


def test_e01_is_reproducible(e01_runs: tuple[Path, Path]) -> None:
    """T-F12-01: 같은 설정으로 두 번 실행한 agents.csv가 latency 열을 빼면 같다."""
    first, second = (read_csv(d / "agents.csv") for d in e01_runs)
    assert len(first) == 150 * 3
    stable = [
        [{k: v for k, v in row.items() if k not in LATENCY_METRICS} for row in rows]
        for rows in (first, second)
    ]
    assert stable[0] == stable[1]
    for name in ("episodes.csv", "paired.csv"):
        assert (e01_runs[0] / name).read_bytes() == (e01_runs[1] / name).read_bytes(), name


def test_every_episode_verifies(e01_runs: tuple[Path, Path]) -> None:
    episode_dirs = sorted((e01_runs[0] / "episodes").iterdir())
    assert len(episode_dirs) == 150
    reports = {d.name: verify_run(load_run(d)) for d in episode_dirs}
    assert {name: r.detail for name, r in reports.items() if not r.ok} == {}


def test_document_result_table_matches_csv(e01_runs: tuple[Path, Path]) -> None:
    """T-F12-02: lineup별 표(GGG team_score 평균, RRR extraction_rate 포함)."""
    episodes = read_csv(e01_runs[0] / "episodes.csv")
    agents = read_csv(e01_runs[0] / "agents.csv")
    table = doc_table("결과")
    assert list(table) == [("RRR",), ("GGG",), ("RGG",)]
    for (lineup,), (n, mean_sd, median, rate, statuses) in table.items():
        scores = seed_values(episodes, lineup, "team_score")
        mean, sd = mean_sd.split("±")
        assert int(n) == len(scores) == 30
        assert_shown(mean, statistics.fmean(scores))
        assert_shown(sd, statistics.stdev(scores))
        assert_shown(median, statistics.median(scores))
        assert_shown(rate, statistics.fmean(seed_values(episodes, lineup, "extraction_rate")))
        count = Counter(a["final_status"] for a in agents if a["lineup"] == lineup)
        expected = [count[s] for s in ("EXTRACTED", "EXHAUSTED", "TIMED_OUT")]
        assert [int(s) for s in statuses.split("/")] == expected


def test_document_paired_table_matches_csv(e01_runs: tuple[Path, Path]) -> None:
    """T-F12-02: 쌍 차이. episodes.csv에서 따로 계산한 값, paired.csv, 문서가 모두 같다."""
    episodes = read_csv(e01_runs[0] / "episodes.csv")
    paired = {row["metric"]: row for row in read_csv(e01_runs[0] / "paired.csv")}
    table = doc_table("쌍 비교")
    assert [key for (key,) in table] == list(paired) == ["team_score", "extraction_rate"]
    for (metric,), (mean, sd, counts, p) in table.items():
        rrr, ggg = (seed_values(episodes, lineup, metric) for lineup in ("RRR", "GGG"))
        diffs = [b - a for a, b in zip(rrr, ggg, strict=True)]
        row = paired[metric]
        assert float(row["mean_diff"]) == pytest.approx(statistics.fmean(diffs))
        assert_shown(mean, statistics.fmean(diffs))
        assert_shown(sd, statistics.stdev(diffs))
        expected = [
            sum(d > 0 for d in diffs),
            sum(d == 0 for d in diffs),
            sum(d < 0 for d in diffs),
        ]
        assert [int(c) for c in counts.split("/")] == expected
        assert [int(row[k]) for k in ("b_greater", "ties", "b_less")] == expected
        assert_shown(p, float(row["sign_test_p"]))


def test_document_agent_table_matches_csv(e01_runs: tuple[Path, Path]) -> None:
    agents = read_csv(e01_runs[0] / "agents.csv")
    table = doc_table("보조 결과")
    assert set(table) == {(a["lineup"], a["policy_id"]) for a in agents}
    for key, (n, extracted, secured, raw, invalid, conflict) in table.items():
        rows = [a for a in agents if (a["lineup"], a["policy_id"]) == key]
        assert int(n) == len(rows)
        assert int(extracted) == sum(int(a["extracted"]) for a in rows)
        assert int(secured) == sum(int(a["secured_loot"]) for a in rows)
        for shown, metric in (
            (raw, "raw_loot"),
            (invalid, "invalid_rate"),
            (conflict, "conflict_rate"),
        ):
            assert_shown(shown, statistics.fmean(float(a[metric]) for a in rows if a[metric]))


def test_document_observations_match_events(e01_runs: tuple[Path, Path]) -> None:
    """ "관찰"의 탈출구 목격 수치. Tick 시작 위치에서 탈출구까지 맨해튼 거리 3 이하면 본 것이다."""
    counts: dict[str, Counter[str]] = {"GGG": Counter(), "RGG": Counter()}
    for episode in sorted((e01_runs[0] / "episodes").iterdir()):
        lineup = episode.name[:3]
        if lineup not in counts:
            continue
        initial = json.loads((episode / "initial_state.json").read_text(encoding="ascii"))
        (exit_at,) = [
            (x, y)
            for y, row in enumerate(initial["spec"]["grid"])
            for x, tile in enumerate(row)
            if tile == "E"
        ]
        saw: set[str] = set()
        saw_ready: set[str] = set()  # 수집품 3개 이상 또는 에너지 20 이하인 상태로 봤다
        last: dict[str, dict[str, Any]] = {}
        for line in (episode / "events.jsonl").read_text(encoding="ascii").splitlines():
            for agent in json.loads(line)["agents"]:
                if agent["policy_id"] != "greedy":
                    continue
                last[agent["agent_id"]] = agent
                counts[lineup]["decisions"] += 1
                counts[lineup]["wander"] += agent["reason_summary"].startswith("rule5")
                x, y = agent["position_before"]
                if abs(x - exit_at[0]) + abs(y - exit_at[1]) <= 3:
                    saw.add(agent["agent_id"])
                    if agent["inventory_before"] >= 3 or agent["energy_before"] <= 20:
                        saw_ready.add(agent["agent_id"])
        for agent_id, agent in last.items():
            extracted = agent["status_after"] == "EXTRACTED"
            loaded = agent["status_after"] == "EXHAUSTED" and agent["inventory_after"] >= 3
            counts[lineup]["extracted"] += extracted
            counts[lineup]["saw"] += agent_id in saw
            counts[lineup]["saw_ready"] += agent_id in saw_ready
            counts[lineup]["saw_ready_extracted"] += extracted and agent_id in saw_ready
            counts[lineup]["loaded"] += loaded
            counts[lineup]["loaded_never_saw"] += loaded and agent_id not in saw

    ggg, rgg = counts["GGG"], counts["RGG"]
    text = e01_section()
    for sentence in (
        f"소진된 Agent가 {ggg['loaded']}명이고, 그중 {ggg['loaded_never_saw']}명은",
        f"`GGG` {ggg['saw_ready']}명 중 {ggg['saw_ready_extracted']}명, "
        f"`RGG` {rgg['saw_ready']}명 중 {rgg['saw_ready_extracted']}명이 탈출했다",
        f"한 번이라도 본 Agent는 {ggg['saw']}명",
        f"그중 {ggg['extracted']}명은 이미 탈출했다",
        f"최대 {ggg['saw'] - ggg['extracted']}명으로",
        f"`GGG` Agent {90 - ggg['extracted']}명 중 {90 - ggg['saw']}명은",
        f"나머지 {90 - ggg['saw']}명은",
        f"Greedy 결정의 {ggg['wander'] / ggg['decisions']:.0%}"
        f"(`GGG` {ggg['decisions']:,}번 중 {ggg['wander']:,}번)",
    ):
        assert sentence in text, sentence


def test_document_mixed_and_pilot_numbers_match_csv(e01_runs: tuple[Path, Path]) -> None:
    """혼합 lineup의 좌석차와 파일럿 수치. 파일럿은 본 실험의 시드 1000~1004 부분과 같다."""
    agents = [a for a in read_csv(e01_runs[0] / "agents.csv") if a["lineup"] == "RGG"]
    diffs = []
    for seed in range(1000, 1030):
        greedy, random = (
            [float(a["score"]) for a in agents if (a["seed"], a["policy_id"]) == (str(seed), p)]
            for p in ("greedy", "random")
        )
        diffs.append(statistics.fmean(greedy) - statistics.fmean(random))
    counts = (sum(d > 0 for d in diffs), sum(d == 0 for d in diffs), sum(d < 0 for d in diffs))
    mixed = (
        f"{statistics.fmean(diffs):+.2f}(SD {statistics.stdev(diffs):.2f}, "
        f"승/무/패 {counts[0]}/{counts[1]}/{counts[2]})"
    )
    assert mixed in e01_section()

    episodes = [r for r in read_csv(e01_runs[0] / "episodes.csv") if int(r["seed"]) <= 1004]
    rate, score = (
        [statistics.fmean(seed_values(episodes, lineup, m)) for lineup in ("RRR", "GGG", "RGG")]
        for m in ("extraction_rate", "team_score")
    )
    pilot = (
        f"탈출률은 `RRR` {rate[0]:.3f}, `GGG` {rate[1]:.3f}, `RGG` {rate[2]:.3f}이고 "
        f"team_score 평균은 {score[0]:.2f}, {score[1]:.2f}, {score[2]:.2f}이다"
    )
    assert pilot in e01_section()


def test_readme_headline_matches_csv(e01_runs: tuple[Path, Path]) -> None:
    """README의 핵심 수치 한 줄과 재현 명령."""
    episodes = read_csv(e01_runs[0] / "episodes.csv")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert COMMAND in readme
    match = re.search(
        r"team_score 평균 Greedy (\S+) 대 Random (\S+), 탈출률 (\S+)% 대 (\S+)%", readme
    )
    assert match is not None
    for shown, lineup in zip(match.groups()[:2], ("GGG", "RRR"), strict=True):
        assert_shown(shown, statistics.fmean(seed_values(episodes, lineup, "team_score")))
    for shown, lineup in zip(match.groups()[2:], ("GGG", "RRR"), strict=True):
        rate = statistics.fmean(seed_values(episodes, lineup, "extraction_rate"))
        assert float(shown) == pytest.approx(round(rate * 100, 1))

    row = read_csv(e01_runs[0] / "paired.csv")[0]
    assert (
        f"{row['b_greater']}승 {row['ties']}무 {row['b_less']}패, "
        f"부호 검정 p = {float(row['sign_test_p']):.3f}"
    ) in readme


def test_pilot_differs_only_in_name_and_seeds() -> None:
    configs = ROOT / "configs"
    main = load_experiment_config(ROOT / CONFIG, configs)
    pilot = load_experiment_config(configs / "experiments" / "e01_pilot.toml", configs)
    assert main.seeds == tuple(range(1000, 1030))
    assert pilot.seeds == tuple(range(1000, 1005))
    for field in ("scenario", "rotate_seats", "record_observations", "overrides", "lineups"):
        assert getattr(pilot, field) == getattr(main, field), field
    assert pilot.comparisons == main.comparisons
    assert pilot.scenario_config == main.scenario_config
