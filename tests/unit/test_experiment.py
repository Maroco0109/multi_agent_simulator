"""실험 설정·좌석 회전·쌍 비교 테스트: F09 T-F09-02·03·07과 `experiment --dry-run`."""

import math
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

import pytest

from mas_sandbox.cli import main
from mas_sandbox.runner.experiment import (
    load_experiment_config,
    make_experiment_id,
    paired_stats,
    plan_episodes,
    seat_rotations,
    sign_test_p,
)
from mas_sandbox.scenarios.config import ConfigError

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "configs"

VALID = """
[experiment]
name = "small"
scenario = "resource_race"
seeds = { start = 7, count = 2 }

[[lineups]]
id = "RRR"
policies = ["random", "random", "random"]

[[lineups]]
id = "RGG"
policies = ["random", "greedy", "greedy"]

[[comparisons]]
a = "RRR"
b = "RGG"
metrics = ["team_score"]
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "experiment.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_config_defaults(tmp_path: Path) -> None:
    config = load_experiment_config(write(tmp_path, VALID), CONFIG_DIR)

    assert config.name == "small"
    assert config.seeds == (7, 8)
    assert config.rotate_seats is True  # 기본은 좌석 회전(PLAN §9.2)
    assert config.record_observations is False  # 실험은 관측 기록을 끈다(DD-20)
    assert [x.id for x in config.lineups] == ["RRR", "RGG"]
    assert config.lineups[1].policies == ("random", "greedy", "greedy")
    assert config.scenario_config.rules.max_ticks == 200
    assert config.to_dict()["seeds"] == {"start": 7, "count": 2}


def test_overrides_reach_scenario_config(tmp_path: Path) -> None:
    text = VALID.replace(
        "seeds = { start = 7, count = 2 }",
        'seeds = { start = 7, count = 2 }\n[experiment.overrides]\n"scenario.max_ticks" = 30\n',
    )
    config = load_experiment_config(write(tmp_path, text), CONFIG_DIR)

    assert config.scenario_config.rules.max_ticks == 30
    assert config.to_dict()["overrides"] == {"scenario.max_ticks": 30}


# T-F09-02의 네 가지(모르는 키, 정책 수 ≠ agents, 중복 lineup id, 없는 lineup을 가리키는 비교)와
# 그 밖의 검증. (설정 문자열 바꾸기, 오류 메시지에 있어야 할 문자열)
INVALID = [
    pytest.param(("[experiment]", "[experiment]\nseed = 1"), "experiment.seed", id="unknown-key"),
    pytest.param(
        ('id = "RRR"', 'id = "RRR"\npolices = []'), "lineups[0].polices", id="unknown-lineup-key"
    ),
    pytest.param(("[experiment]", "colour = 1\n[experiment]"), "colour", id="unknown-top-key"),
    pytest.param(
        ('["random", "random", "random"]', '["random", "random"]'),
        "scenario.agents(3)",
        id="policy-count",
    ),
    pytest.param(('id = "RGG"', 'id = "RRR"'), "중복된 lineup id", id="duplicate-lineup"),
    pytest.param(('id = "RGG"', 'id = "rrr"'), "중복된 lineup id ('RRR'", id="duplicate-casefold"),
    pytest.param(('id = "RGG"', f'id = "{"G" * 65}"'), "64자 이하", id="long-lineup-id"),
    pytest.param(('name = "small"', f'name = "{"s" * 65}"'), "64자 이하", id="long-name"),
    pytest.param(
        (
            'metrics = ["team_score"]',
            'metrics = ["team_score"]\n[[comparisons]]\na = "RRR"\nb = "RGG"\n'
            'metrics = ["ticks_run"]',
        ),
        "비교가 이미 있다",
        id="duplicate-comparison",
    ),
    pytest.param(
        ('b = "RGG"', 'b = "GGG"'), "comparisons[0].b = 'GGG': 없는 lineup", id="no-lineup"
    ),
    pytest.param(('b = "RGG"', 'b = "RRR"'), "a와 b가 같은", id="same-lineup"),
    pytest.param(('"team_score"]', '"score"]'), "쌍 비교할 수 없는 지표", id="bad-metric"),
    pytest.param(('"team_score"]', '"team_score", "team_score"]'), "중복된 지표", id="dup-metric"),
    pytest.param(('name = "small"', 'name = "Small run"'), "experiment.name", id="bad-name"),
    pytest.param(('name = "small"', ""), "experiment.name가 없다", id="missing-name"),
    pytest.param(("count = 2", "count = 0"), "experiment.seeds.count = 0", id="zero-seeds"),
    pytest.param(("start = 7", "start = -1"), "experiment.seeds.start", id="negative-seed"),
    pytest.param(("start = 7", 'start = "7"'), "정수여야 한다", id="seed-type"),
    pytest.param(
        ('scenario = "resource_race"', 'scenario = "RESOURCE_RACE"'),
        "알 수 없는 시나리오",
        id="scenario-case",
    ),
    pytest.param(
        ("count = 2 }", 'count = 2 }\n[experiment.overrides]\n"energy.maxx" = 1'),
        "energy.maxx",
        id="override-unknown-key",
    ),
    pytest.param(
        ("count = 2 }", 'count = 2 }\n[experiment.overrides]\n"vision.radius" = 0'),
        "vision.radius = 0",
        id="override-range",
    ),
    pytest.param(
        ('"random", "greedy", "greedy"', '"random", "greedy", "unknown_policy"'),
        "lineups[1].policies[2] = 'unknown_policy'",
        id="unknown-policy",
    ),
    pytest.param(('id = "RGG"', 'id = "R-G"'), "lineups[1].id", id="bad-lineup-id"),
    pytest.param(("count = 2 }", "count = 2 }\nrotate_seats = 1"), "true 또는 false", id="bool"),
    pytest.param(("[[comparisons]]", "[comparisons]"), "comparisons: 배열", id="not-array"),
]


@pytest.mark.parametrize(("change", "message"), INVALID)
def test_invalid_config_is_rejected(tmp_path: Path, change: tuple[str, str], message: str) -> None:
    """T-F09-02: 각각 `ConfigError`이고 메시지에 문제 키가 있다."""
    old, new = change
    assert old in VALID
    path = write(tmp_path, VALID.replace(old, new, 1))

    with pytest.raises(ConfigError) as exc_info:
        load_experiment_config(path, CONFIG_DIR)
    assert message in str(exc_info.value)
    assert str(path) in str(exc_info.value)


@pytest.mark.parametrize(
    "change",
    [
        ("[experiment]", "[experiment]\nseed = 1"),
        ('["random", "random", "random"]', '["random", "random"]'),
        ('id = "RGG"', 'id = "RRR"'),
        ('b = "RGG"', 'b = "GGG"'),
    ],
    ids=["unknown-key", "policy-count", "duplicate-lineup", "no-lineup"],
)
def test_invalid_config_exit_code_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change: tuple[str, str],
) -> None:
    """T-F09-02: CLI는 종료 코드 2이고 실행·디렉터리 생성 전에 끝난다."""
    monkeypatch.chdir(ROOT)
    path = write(tmp_path, VALID.replace(*change, 1))
    out = tmp_path / "runs"

    assert main(["experiment", "--config", str(path), "--out", str(out)]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("mas_sandbox experiment: 오류: ")
    assert captured.out == ""
    assert not out.exists()


def test_missing_config_file_exit_code_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["experiment", "--config", str(tmp_path / "none.toml"), "--dry-run"]) == 2
    assert "실험 설정 파일이 없다" in capsys.readouterr().err


def test_seat_rotations() -> None:
    """T-F09-03: RGG → 3개, GGG → 1개, rotate_seats=false → 원래 배치 1개(DD-29)."""
    r, g = "random", "greedy"
    assert seat_rotations([r, g, g], True) == [(r, g, g), (g, g, r), (g, r, g)]
    assert seat_rotations([g, g, g], True) == [(g, g, g)]
    assert seat_rotations([r, g, g], False) == [(r, g, g)]
    # 주기 2인 배치는 회전 0·1만 서로 다르다. 목록 위치가 회전 번호다.
    assert seat_rotations([r, g, r, g], True) == [(r, g, r, g), (g, r, g, r)]


def test_plan_order_and_ids(tmp_path: Path) -> None:
    """lineup(설정 순) → 시드 → 회전 순. 같은 시드의 회전이 이어진다(DD-29)."""
    config = load_experiment_config(write(tmp_path, VALID), CONFIG_DIR)
    plans = plan_episodes(config)

    assert [p.episode_id for p in plans] == [
        "RRR-r0-s7",
        "RRR-r0-s8",
        "RGG-r0-s7",
        "RGG-r1-s7",
        "RGG-r2-s7",
        "RGG-r0-s8",
        "RGG-r1-s8",
        "RGG-r2-s8",
    ]
    assert plans[3].policies == ("greedy", "greedy", "random")
    assert (plans[3].lineup, plans[3].rotation, plans[3].seed) == ("RGG", 1, 7)


def test_dry_run_lists_episodes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--dry-run`은 실행하지 않고 목록과 개수만 출력한다. 기록 디렉터리를 만들지 않는다."""
    monkeypatch.chdir(tmp_path)  # 기본 --out(runs)이 생기는지 보려고 빈 폴더에서 실행
    path = write(tmp_path, VALID.replace('scenario = "resource_race"', 'scenario = "rr"'))
    # `--scenario`처럼 현재 디렉터리의 configs/<ID>.toml을 쓴다. 맵은 설정 기준 상대 경로(F02).
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "rr.toml").write_text(
        '[scenario]\nmap = "resource_race_01.txt"\n', encoding="utf-8"
    )
    (tmp_path / "configs" / "resource_race_01.txt").write_bytes(
        (CONFIG_DIR / "maps" / "resource_race_01.txt").read_bytes()
    )

    assert main(["experiment", "--config", str(path), "--dry-run"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "실험 small · 시나리오 rr · 시드 7~8 (2개) · 좌석 회전 켜짐"
    assert lines[1].split() == ["RRR-r0-s7", "random,random,random"]
    assert lines[4].split() == ["RGG-r1-s7", "greedy,greedy,random"]
    assert lines[-1] == "에피소드 8개 (RRR 2 · RGG 6)"
    assert len(lines) == 1 + 8 + 1
    assert not (tmp_path / "runs").exists()


def test_baseline_config_dry_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`configs/experiments/baseline.toml`: 30개 시드 × (RRR 1 + GGG 1 + RGG 3) = 150."""
    monkeypatch.chdir(ROOT)
    assert main(["experiment", "--config", "configs/experiments/baseline.toml", "--dry-run"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "에피소드 150개 (RRR 30 · GGG 30 · RGG 90)"


def test_paired_formula() -> None:
    """T-F09-07: 차이 +2, +1, 0, −1, +3 → 평균 1.0, 승/무/패 3/1/1, 부호 검정 p = 0.625."""
    pairs = [(0, 2), (1, 2), (3, 3), (2, 1), (0, 3)]
    stats = paired_stats(pairs)

    assert stats.n == 5
    assert stats.mean_diff == 1.0
    assert (stats.b_greater, stats.ties, stats.b_less) == (3, 1, 1)
    assert stats.sign_test_p == 0.625  # 무승부 제외 n=4, 3승: 2 × (C(4,0)+C(4,1)) / 2^4
    assert stats.std_diff == math.sqrt(2.5)  # 편차 1, 0, −1, −2, 2 → 제곱합 10 / (5 − 1)
    assert (stats.mean_a, stats.mean_b) == (1.2, 2.2)


def test_paired_ties_are_exact() -> None:
    """분수로 계산하므로 1/3 + 2/3과 1/3 × 3 같은 회전 평균도 정확히 동률이다."""
    a = (Fraction(1, 3) + Fraction(2, 3) + 0) / 3
    b = (Fraction(1, 3) * 3) / 3
    stats = paired_stats([(a, b)])
    assert (stats.ties, stats.mean_diff, stats.std_diff, stats.sign_test_p) == (1, 0.0, None, 1.0)


def test_sign_test_p_values() -> None:
    assert sign_test_p(0, 0) == 1.0
    assert sign_test_p(5, 0) == 0.0625  # 2 / 2^5
    assert sign_test_p(0, 5) == 0.0625
    assert sign_test_p(3, 3) == 1.0  # 2 × 42/64 > 1 → 1로 자른다
    assert sign_test_p(8, 1) == 2 * (1 + 9) / 2**9


def test_paired_without_pairs() -> None:
    stats = paired_stats([])
    assert (stats.n, stats.mean_diff, stats.sign_test_p) == (0, None, None)


def test_make_experiment_id() -> None:
    now = datetime(2026, 12, 16, 12, 34, 56, tzinfo=timezone(timedelta(hours=9)))
    assert make_experiment_id("baseline", now) == "exp_baseline_20261216-033456"
    assert make_experiment_id("e01", now.astimezone(UTC)) == "exp_e01_20261216-033456"
    with pytest.raises(ValueError, match="시간대"):
        make_experiment_id("baseline", datetime(2026, 12, 16))
    with pytest.raises(ValueError, match="실험 이름"):
        make_experiment_id("../x", now)
