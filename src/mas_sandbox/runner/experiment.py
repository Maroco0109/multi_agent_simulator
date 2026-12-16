"""반복 실험(F09, PLAN §3.2·§9.2, DD-19·22·29).

시드 목록 × lineup × 좌석 회전을 순서대로 돌려 에피소드마다 F08 기록을 남기고, 끝나면 CSV로
집계한다.

- 설정: TOML(`configs/experiments/*.toml`)을 `load_experiment_config()`로 읽는다. 알 수 없는 키는
  전체 경로(`lineups[0].polices`)를, 범위 위반은 키·값·허용 범위를 담은 `ConfigError`다(DD-19).
  시나리오 설정과 덮어쓰기(`[experiment.overrides]`)는 F02 `load_scenario_config()`가 검증한다.
- 좌석 회전(DD-29): 회전 `r`에서 좌석 `i`는 `lineup[(i + r) % n]`. 같은 배치는 하나만 남긴다.
- 순서: lineup(설정 순) → 시드 → 회전. 같은 시드의 회전은 한 묶음으로 이어서 돈다.
- 출력 `runs/exp_<name>_<UTC 시각>/`(DD-22): `experiment_manifest.json`, `episodes/<id>/`(F08 형식),
  `agents.csv`, `episodes.csv`, `summary_by_policy.csv`, `paired.csv`.
- 실패 격리: 에피소드 하나가 예외로 끝나면 그 기록(F08 `failed`)과 manifest에 남기고 다음으로 간다.
  `KeyboardInterrupt` 같은 `BaseException`은 manifest를 `aborted`로 바꾼 뒤 다시 던진다.

쌍 비교(`paired.csv`)는 같은 시드의 에피소드끼리 짝짓는다. 한 에피소드의 Agent들은 같은 자원을 두고
경쟁해 독립 표본이 아니므로 분석 단위는 에피소드 값이고, 회전이 여러 개면 그 시드의 회전 평균이다.
한쪽이라도 그 시드의 회전 중 실패한 에피소드가 있으면 그 시드는 짝에서 뺀다.

이 모듈은 `mas_sandbox.runner` 패키지에서 다시 내보내지 않는다. 기록기(`telemetry`)가 `runner`를
import하므로, 패키지 `__init__`에서 이 모듈을 불러오면 순환 import가 된다.
"""

from __future__ import annotations

import csv
import json
import math
import os
import platform
import re
import shutil
import statistics
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Literal

import mas_sandbox
from mas_sandbox.core.rng import SEED_LIMIT
from mas_sandbox.policies import available_policies
from mas_sandbox.runner.episode import EpisodeRunner
from mas_sandbox.scenarios.config import (
    ConfigError,
    ScenarioConfig,
    load_scenario_config,
    scenario_config_path,
)
from mas_sandbox.telemetry.metrics import (
    AGENT_METRICS,
    EPISODE_METRICS,
    NUMERIC_AGENT_METRICS,
    PAIRED_METRICS,
    episode_values,
)
from mas_sandbox.telemetry.recorder import SUMMARY, RunRecorder, git_revision
from mas_sandbox.telemetry.schema import dumps_document, error_to_dict

EXPERIMENT_SCHEMA_VERSION = 1
"""`experiment_manifest.json` 형식의 버전."""

MANIFEST = "experiment_manifest.json"
EPISODES_DIR = "episodes"
AGENTS_CSV = "agents.csv"
EPISODES_CSV = "episodes.csv"
SUMMARY_CSV = "summary_by_policy.csv"
PAIRED_CSV = "paired.csv"

SEED_COUNT_LIMIT = 10000
"""시드 개수의 위쪽 한계. 오타(`count = 30000`)로 몇 시간짜리 실험이 시작되지 않게 한다."""

_NAME = re.compile(r"[a-z0-9_]{1,64}")
"""실험 이름. 디렉터리 이름 `exp_<name>_<시각>`에 들어가므로 경로 구분자와 지나친 길이를 막는다
(파일 이름 한도 255바이트에 닿으면 설정 오류가 아니라 실행 중 OSError가 된다)."""

_LINEUP_ID = re.compile(r"[A-Za-z0-9_]{1,64}")
"""lineup id. 에피소드 디렉터리 `<lineup>-r<회전>-s<시드>`의 `-`와 섞이지 않게 `-`를 받지 않는다.
대소문자만 다른 id는 중복으로 본다(macOS 기본 파일 시스템은 대소문자를 가리지 않아 디렉터리가
겹친다)."""

_EXPERIMENT_KEYS = ("name", "scenario", "seeds", "rotate_seats", "record_observations", "overrides")
_SEED_KEYS = ("start", "count")
_LINEUP_KEYS = ("id", "policies")
_COMPARISON_KEYS = ("a", "b", "metrics")
_TOP_KEYS = ("experiment", "lineups", "comparisons")

EpisodeStatus = Literal["completed", "failed"]


# --- 설정 -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Lineup:
    """좌석 순 정책 배치. `policies[i]`가 좌석 `i + 1`(`agent_0{i+1}`)의 정책이다(회전 0)."""

    id: str
    policies: tuple[str, ...]


@dataclass(frozen=True)
class Comparison:
    """쌍 비교 하나. 차이는 `b − a`다."""

    a: str
    b: str
    metrics: tuple[str, ...]


@dataclass(frozen=True)
class ExperimentConfig:
    """검증을 마친 실험 설정. `load_experiment_config()`로 만든다.

    `seeds`는 `start`부터 `count`개의 연속 정수다. `scenario_config`는 덮어쓰기까지 적용한 최종
    시나리오 설정이고, 모든 에피소드가 이 하나를 같이 쓴다(맵 파일을 다시 읽지 않는다).
    """

    name: str
    scenario: str
    seeds: tuple[int, ...]
    rotate_seats: bool
    record_observations: bool
    overrides: Mapping[str, object]
    lineups: tuple[Lineup, ...]
    comparisons: tuple[Comparison, ...]
    scenario_config: ScenarioConfig = field(repr=False)

    def to_dict(self) -> dict[str, object]:
        """설정 파일과 같은 구조(manifest 기록용)."""
        return {
            "name": self.name,
            "scenario": self.scenario,
            "seeds": {"start": self.seeds[0], "count": len(self.seeds)},
            "rotate_seats": self.rotate_seats,
            "record_observations": self.record_observations,
            "overrides": dict(self.overrides),
            "lineups": [{"id": x.id, "policies": list(x.policies)} for x in self.lineups],
            "comparisons": [
                {"a": c.a, "b": c.b, "metrics": list(c.metrics)} for c in self.comparisons
            ],
        }


def _table(value: object, path: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{path}: 표여야 한다 ({type(value).__name__})", key=path)
    return value


def _check_keys(table: Mapping[str, object], allowed: Sequence[str], path: str) -> None:
    for key in table:
        if key not in allowed:
            full = f"{path}.{key}" if path else key
            raise ConfigError(
                f"알 수 없는 설정 키 {full} (허용: {', '.join(allowed)})",
                key=full,
            )


def _required(table: Mapping[str, object], key: str, path: str) -> object:
    if key not in table:
        full = f"{path}.{key}" if path else key
        raise ConfigError(f"{full}가 없다", key=full)
    return table[key]


def _str(value: object, path: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{path} = {value!r}: 문자열이어야 한다", key=path)
    return value


def _bool(value: object, path: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{path} = {value!r}: true 또는 false여야 한다", key=path)
    return value


def _int(value: object, path: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{path} = {value!r}: 정수여야 한다", key=path)
    if not low <= value <= high:
        raise ConfigError(f"{path} = {value}: 허용 범위 {low}~{high}", key=path)
    return value


def _list(value: object, path: str) -> list[object]:
    if not isinstance(value, list):
        raise ConfigError(f"{path}: 배열이어야 한다 ({type(value).__name__})", key=path)
    return value


def _seeds(value: object) -> tuple[int, ...]:
    table = _table(value, "experiment.seeds")
    _check_keys(table, _SEED_KEYS, "experiment.seeds")
    start = _int(
        _required(table, "start", "experiment.seeds"), "experiment.seeds.start", 0, SEED_LIMIT - 1
    )
    count = _int(
        _required(table, "count", "experiment.seeds"),
        "experiment.seeds.count",
        1,
        min(SEED_COUNT_LIMIT, SEED_LIMIT - start),
    )
    return tuple(range(start, start + count))


def _lineups(value: object, agents: int) -> tuple[Lineup, ...]:
    items = _list(value, "lineups")
    if not items:
        raise ConfigError("lineups: lineup이 하나 이상 있어야 한다", key="lineups")
    lineups: list[Lineup] = []
    for index, item in enumerate(items):
        path = f"lineups[{index}]"
        table = _table(item, path)
        _check_keys(table, _LINEUP_KEYS, path)
        lineup_id = _str(_required(table, "id", path), f"{path}.id")
        if not _LINEUP_ID.fullmatch(lineup_id):
            raise ConfigError(
                f"{path}.id = {lineup_id!r}: 영문자·숫자·밑줄 64자 이하만 쓴다", key=f"{path}.id"
            )
        if same := [x.id for x in lineups if x.id.casefold() == lineup_id.casefold()]:
            raise ConfigError(
                f"{path}.id = {lineup_id!r}: 중복된 lineup id ({same[0]!r}, 대소문자 무시)",
                key=f"{path}.id",
            )
        policies = tuple(
            _str(p, f"{path}.policies[{i}]")
            for i, p in enumerate(_list(_required(table, "policies", path), f"{path}.policies"))
        )
        if len(policies) != agents:
            raise ConfigError(
                f"{path}.policies: 정책 {len(policies)}개({', '.join(policies)})가 "
                f"scenario.agents({agents})와 다르다",
                key=f"{path}.policies",
            )
        for i, policy in enumerate(policies):
            if policy not in available_policies():
                raise ConfigError(
                    f"{path}.policies[{i}] = {policy!r}: 알 수 없는 정책 "
                    f"(사용 가능: {', '.join(available_policies())})",
                    key=f"{path}.policies[{i}]",
                )
        lineups.append(Lineup(lineup_id, policies))
    return tuple(lineups)


def _comparisons(value: object, lineups: Sequence[Lineup]) -> tuple[Comparison, ...]:
    known = [x.id for x in lineups]
    comparisons: list[Comparison] = []
    for index, item in enumerate(_list(value, "comparisons")):
        path = f"comparisons[{index}]"
        table = _table(item, path)
        _check_keys(table, _COMPARISON_KEYS, path)
        sides: list[str] = []
        for side in ("a", "b"):
            lineup_id = _str(_required(table, side, path), f"{path}.{side}")
            if lineup_id not in known:
                raise ConfigError(
                    f"{path}.{side} = {lineup_id!r}: 없는 lineup (있는 것: {', '.join(known)})",
                    key=f"{path}.{side}",
                )
            sides.append(lineup_id)
        if sides[0] == sides[1]:
            raise ConfigError(f"{path}: a와 b가 같은 lineup이다 ({sides[0]!r})", key=path)
        metrics = tuple(
            _str(m, f"{path}.metrics[{i}]")
            for i, m in enumerate(_list(_required(table, "metrics", path), f"{path}.metrics"))
        )
        if not metrics:
            raise ConfigError(
                f"{path}.metrics: 지표가 하나 이상 있어야 한다", key=f"{path}.metrics"
            )
        for i, metric in enumerate(metrics):
            if metric not in PAIRED_METRICS:
                raise ConfigError(
                    f"{path}.metrics[{i}] = {metric!r}: 쌍 비교할 수 없는 지표 "
                    f"(허용: {', '.join(PAIRED_METRICS)})",
                    key=f"{path}.metrics[{i}]",
                )
            if metric in metrics[:i]:
                raise ConfigError(
                    f"{path}.metrics[{i}] = {metric!r}: 중복된 지표", key=f"{path}.metrics[{i}]"
                )
        if any((c.a, c.b) == (sides[0], sides[1]) for c in comparisons):
            raise ConfigError(
                f"{path}: a = {sides[0]!r}, b = {sides[1]!r} 비교가 이미 있다", key=path
            )
        comparisons.append(Comparison(sides[0], sides[1], metrics))
    return tuple(comparisons)


def load_experiment_config(path: Path, config_dir: Path) -> ExperimentConfig:
    """`path`의 실험 설정을 읽고 검증한다. 오류는 `ConfigError`(메시지에 파일 경로가 붙는다).

    `experiment.scenario`는 `run --scenario`와 같은 ID이고 `config_dir/<ID>.toml`을 가리킨다.
    """
    try:
        return _load_experiment_config(path, config_dir)
    except ConfigError as err:
        raise ConfigError(f"{path}: {err}", key=err.key) from err


def _load_experiment_config(path: Path, config_dir: Path) -> ExperimentConfig:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError("실험 설정 파일이 없다") from None
    except OSError as err:
        raise ConfigError(f"실험 설정 파일을 읽을 수 없다 ({err.strerror})") from err
    try:
        top: Mapping[str, object] = tomllib.loads(data.decode("utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        raise ConfigError(f"TOML 형식 오류: {err}") from err
    _check_keys(top, _TOP_KEYS, "")

    experiment = _table(_required(top, "experiment", ""), "experiment")
    _check_keys(experiment, _EXPERIMENT_KEYS, "experiment")
    name = _str(_required(experiment, "name", "experiment"), "experiment.name")
    if not _NAME.fullmatch(name):
        raise ConfigError(
            f"experiment.name = {name!r}: 영문 소문자·숫자·밑줄 64자 이하만 쓴다",
            key="experiment.name",
        )
    scenario = _str(_required(experiment, "scenario", "experiment"), "experiment.scenario")
    seeds = _seeds(_required(experiment, "seeds", "experiment"))
    rotate_seats = _bool(experiment.get("rotate_seats", True), "experiment.rotate_seats")
    record_observations = _bool(
        experiment.get("record_observations", False), "experiment.record_observations"
    )
    overrides = dict(_table(experiment.get("overrides", {}), "experiment.overrides"))

    scenario_path = scenario_config_path(scenario, config_dir)
    try:
        scenario_config = load_scenario_config(scenario_path, overrides)
    except ConfigError as err:
        raise ConfigError(
            f"시나리오 {scenario}({scenario_path})와 experiment.overrides: {err}", key=err.key
        ) from err

    lineups = _lineups(_required(top, "lineups", ""), scenario_config.agents)
    comparisons = _comparisons(top.get("comparisons", []), lineups)
    return ExperimentConfig(
        name=name,
        scenario=scenario,
        seeds=seeds,
        rotate_seats=rotate_seats,
        record_observations=record_observations,
        overrides=overrides,
        lineups=lineups,
        comparisons=comparisons,
        scenario_config=scenario_config,
    )


# --- 에피소드 목록 ------------------------------------------------------------------------------


def seat_rotations(policies: Sequence[str], rotate: bool) -> list[tuple[str, ...]]:
    """좌석 회전(DD-29). 회전 `r`에서 좌석 `i`(0부터)는 `policies[(i + r) % n]`을 받는다.

    같은 배치는 처음 것만 남긴다(`RRR` → 1개, `RGG` → 3개). 회전은 순환군이라 서로 다른 배치는
    항상 `r = 0, 1, …, d − 1`이고, 그래서 돌려준 목록의 위치가 곧 회전 번호 `r`이다.
    `rotate`가 거짓이면 원래 배치 하나만 돌려준다.
    """
    original = tuple(policies)
    if not rotate:
        return [original]
    n = len(original)
    arrangements: list[tuple[str, ...]] = []
    for r in range(n):
        arrangement = tuple(original[(i + r) % n] for i in range(n))
        if arrangement in arrangements:
            break  # 주기에 닿았다. 이후 회전은 앞의 것과 같다.
        arrangements.append(arrangement)
    return arrangements


@dataclass(frozen=True)
class EpisodePlan:
    """실험의 에피소드 하나. `episode_id` = `<lineup>-r<rotation>-s<seed>`(DD-22)."""

    episode_id: str
    lineup: str
    rotation: int
    seed: int
    policies: tuple[str, ...]


def plan_episodes(config: ExperimentConfig) -> tuple[EpisodePlan, ...]:
    """돌릴 에피소드 목록. lineup(설정 순) → 시드 → 회전 순이다."""
    plans: list[EpisodePlan] = []
    for lineup in config.lineups:
        rotations = seat_rotations(lineup.policies, config.rotate_seats)
        for seed in config.seeds:
            for rotation, policies in enumerate(rotations):
                episode_id = f"{lineup.id}-r{rotation}-s{seed}"
                plans.append(EpisodePlan(episode_id, lineup.id, rotation, seed, policies))
    return tuple(plans)


# --- 실행 -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class EpisodeOutcome:
    """끝난 에피소드 하나. 완료면 `summary`(저장된 `summary.json`), 실패면 `error`가 있다."""

    plan: EpisodePlan
    status: EpisodeStatus
    summary: Mapping[str, object] | None
    error: Mapping[str, object] | None


@dataclass(frozen=True)
class PairedStats:
    """쌍 비교 결과. 차이는 `b − a`. 짝이 없으면(`n == 0`) 평균·표준편차·p값이 `None`이다."""

    n: int
    mean_a: float | None
    mean_b: float | None
    mean_diff: float | None
    std_diff: float | None
    b_greater: int
    ties: int
    b_less: int
    sign_test_p: float | None


@dataclass(frozen=True)
class PairedRow:
    comparison: Comparison
    metric: str
    stats: PairedStats


@dataclass(frozen=True)
class ExperimentResult:
    exp_dir: Path
    episodes: tuple[EpisodeOutcome, ...]
    paired: tuple[PairedRow, ...]

    @property
    def failed(self) -> tuple[EpisodeOutcome, ...]:
        return tuple(e for e in self.episodes if e.status == "failed")


def make_experiment_id(name: str, now: datetime) -> str:
    """`exp_<name>_<UTC YYYYMMDD-HHMMSS>`(DD-22). `now`는 시간대가 있어야 한다."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"실험 이름은 영문 소문자·숫자·밑줄이어야 한다: {name!r}")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError(f"시간대가 있는 datetime이어야 한다: {now!r}")
    return f"exp_{name}_{now.astimezone(UTC):%Y%m%d-%H%M%S}"


def _write_document(path: Path, document: object) -> None:
    """임시 파일에 쓴 뒤 `os.replace`로 바꿔 끼운다(F08 기록기와 같은 방식)."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(dumps_document(document), encoding="ascii", newline="\n")
    os.replace(temporary, path)


def _read_json(path: Path) -> Mapping[str, object]:
    value = json.loads(path.read_text(encoding="ascii"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: JSON 객체가 아니다")
    return value


class ExperimentRun:
    """실험 하나를 `exp_dir`에 실행한다.

    `start()`는 디렉터리를 만들고(이미 있으면 `FileExistsError`, DD-22) manifest를 `running`으로
    쓴다. CLI는 `start()`를 따로 불러 디렉터리 충돌(종료 코드 2)을 실행 실패와 가른다. `run()`은
    시작하지 않았으면 시작한 뒤 모든 에피소드를 돌리고 집계한다. 에피소드가 끝날 때마다
    `on_episode(순번, 결과)`를 부르고 manifest의 그 에피소드 상태를 갱신한다.
    """

    def __init__(
        self,
        config: ExperimentConfig,
        exp_dir: Path,
        *,
        config_file: Path | None = None,
        created_at: datetime | None = None,
        on_episode: Callable[[int, EpisodeOutcome], None] | None = None,
    ) -> None:
        self.config = config
        self.exp_dir = Path(exp_dir)
        self.plans = plan_episodes(config)
        self._config_file = config_file
        self._created_at = created_at
        self._on_episode = on_episode
        self._episode_states: list[dict[str, object]] = [
            {
                "episode_id": plan.episode_id,
                "lineup": plan.lineup,
                "rotation": plan.rotation,
                "seed": plan.seed,
                "policies": list(plan.policies),
                "status": "pending",
                "error": None,
            }
            for plan in self.plans
        ]
        self._manifest: dict[str, object] | None = None
        self._ran = False

    def _build_manifest(self) -> dict[str, object]:
        created_at = (self._created_at or datetime.now(UTC)).astimezone(UTC)
        commit, dirty = git_revision()
        scenario = self.config.scenario_config
        return {
            "schema_version": EXPERIMENT_SCHEMA_VERSION,
            "experiment_id": self.exp_dir.name,
            "created_at": created_at.isoformat(timespec="seconds"),
            "engine_version": mas_sandbox.__version__,
            "git_commit": commit,
            "git_dirty": dirty,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "config_file": None if self._config_file is None else str(self._config_file),
            "experiment": self.config.to_dict(),
            "scenario": scenario.to_dict(),
            "map_sha256": scenario.map_sha256,
            "status": "running",
            "error": None,
            "episodes": self._episode_states,
        }

    def _write_manifest(self, status: str, error: Mapping[str, object] | None = None) -> None:
        assert self._manifest is not None
        self._manifest["status"] = status
        self._manifest["error"] = None if error is None else dict(error)
        _write_document(self.exp_dir / MANIFEST, self._manifest)

    def start(self) -> None:
        """디렉터리와 manifest(`running`)를 만든다. 이미 시작했으면 아무것도 하지 않는다."""
        if self._manifest is not None:
            return
        manifest = self._build_manifest()
        self.exp_dir.mkdir(parents=True, exist_ok=False)  # 이미 있으면 FileExistsError(DD-22)
        try:
            (self.exp_dir / EPISODES_DIR).mkdir()
            self._manifest = manifest
            self._write_manifest("running")
        except BaseException:
            # 방금 만든 디렉터리라 다른 내용이 없다. 표시 없는 반쪽 실험을 남기지 않는다(F08 방식).
            self._manifest = None
            shutil.rmtree(self.exp_dir, ignore_errors=True)
            raise

    def run(self) -> ExperimentResult:
        """모든 에피소드를 돌리고 집계한다. 한 `ExperimentRun`은 한 번만 실행한다."""
        if self._ran:
            raise RuntimeError(f"이미 실행한 실험이다: {self.exp_dir}")
        self._ran = True
        self.start()
        outcomes: list[EpisodeOutcome] = []
        running: int | None = None
        try:
            for index, plan in enumerate(self.plans):
                running = index
                outcome = self._run_episode(plan)
                outcomes.append(outcome)
                self._episode_states[index]["status"] = outcome.status
                self._episode_states[index]["error"] = (
                    None if outcome.error is None else dict(outcome.error)
                )
                running = None
                self._write_manifest("running")
                if self._on_episode is not None:
                    self._on_episode(index, outcome)
            paired = write_aggregates(self.exp_dir, self.config, outcomes)
        except BaseException as error:
            if running is not None:  # 그 에피소드 자신의 기록은 F08 `failed`다.
                self._episode_states[running]["status"] = "aborted"
                self._episode_states[running]["error"] = error_to_dict(error)
            try:
                self._write_manifest("aborted", error_to_dict(error))
            except Exception as write_error:  # 원래 예외를 가리지 않는다.
                error.add_note(f"experiment manifest 갱신 실패: {write_error!r}")
            raise
        failed = any(o.status == "failed" for o in outcomes)
        self._write_manifest("failed" if failed else "completed")
        return ExperimentResult(self.exp_dir, tuple(outcomes), paired)

    def _run_episode(self, plan: EpisodePlan) -> EpisodeOutcome:
        episode_dir = self.exp_dir / EPISODES_DIR / plan.episode_id
        recorder = RunRecorder(episode_dir, record_observations=self.config.record_observations)
        try:
            runner = EpisodeRunner(
                self.config.scenario_config, plan.seed, plan.policies, listeners=[recorder]
            )
            runner.run()
            summary = _read_json(episode_dir / SUMMARY)
        except Exception as error:  # BaseException(Ctrl-C 등)은 실험 전체를 멈춘다.
            recorder.close()
            return EpisodeOutcome(plan, "failed", None, error_to_dict(error))
        return EpisodeOutcome(plan, "completed", summary, None)


def run_experiment(
    config: ExperimentConfig,
    exp_dir: Path,
    *,
    created_at: datetime | None = None,
    on_episode: Callable[[int, EpisodeOutcome], None] | None = None,
) -> ExperimentResult:
    """`ExperimentRun(config, exp_dir, ...).run()`의 줄임."""
    return ExperimentRun(config, exp_dir, created_at=created_at, on_episode=on_episode).run()


# --- 집계 -------------------------------------------------------------------------------------


def sign_test_p(b_greater: int, b_less: int) -> float:
    """정확 부호 검정(이항, p = 1/2)의 양측 p값. 동률은 이미 뺀 수를 받는다. 둘 다 0이면 1.0."""
    n = b_greater + b_less
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b_greater, b_less) + 1))
    return float(min(Fraction(1), Fraction(2 * tail, 2**n)))


def paired_stats(pairs: Sequence[tuple[Fraction | int, Fraction | int]]) -> PairedStats:
    """`(a, b)` 쌍 목록의 쌍 비교. 차이 = `b − a`, 표준편차는 표본 표준편차(n − 1)다.

    계산은 분수로 하고 마지막에 float으로 바꾼다. 그래서 같은 값끼리의 차이는 정확히 0(동률)이다.
    """
    n = len(pairs)
    diffs = [Fraction(b) - Fraction(a) for a, b in pairs]
    greater = sum(1 for d in diffs if d > 0)
    less = sum(1 for d in diffs if d < 0)
    if n == 0:
        return PairedStats(0, None, None, None, None, 0, 0, 0, None)
    return PairedStats(
        n=n,
        mean_a=float(sum((Fraction(a) for a, _ in pairs), Fraction(0)) / n),
        mean_b=float(sum((Fraction(b) for _, b in pairs), Fraction(0)) / n),
        mean_diff=float(sum(diffs, Fraction(0)) / n),
        std_diff=float(statistics.stdev(diffs)) if n >= 2 else None,
        b_greater=greater,
        ties=n - greater - less,
        b_less=less,
        sign_test_p=sign_test_p(greater, less),
    )


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Fraction):
        return repr(float(value))
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([_cell(v) for v in row] for row in rows)


def _metrics(summary: Mapping[str, object]) -> Mapping[str, object]:
    metrics = summary.get("metrics")
    if not isinstance(metrics, Mapping):
        raise ValueError("summary.json에 metrics가 없다")
    return metrics


def _agent_rows(summary: Mapping[str, object]) -> list[Mapping[str, object]]:
    agents = _metrics(summary).get("agents")
    if not isinstance(agents, list) or not all(isinstance(a, Mapping) for a in agents):
        raise ValueError("summary.json metrics.agents가 객체 목록이 아니다")
    return list(agents)


def _episode_row(summary: Mapping[str, object]) -> Mapping[str, object]:
    episode = _metrics(summary).get("episode")
    if not isinstance(episode, Mapping):
        raise ValueError("summary.json metrics.episode가 객체가 아니다")
    return episode


def _describe(values: Sequence[int | float]) -> list[object]:
    """n, 평균, 표본 표준편차, 중앙값, 최솟값, 최댓값. 값이 없으면 n만 0이고 나머지는 빈 칸."""
    n = len(values)
    if n == 0:
        return [0, None, None, None, None, None]
    return [
        n,
        math.fsum(values) / n,
        statistics.stdev(values) if n >= 2 else None,
        float(statistics.median(values)),
        min(values),
        max(values),
    ]


def write_aggregates(
    exp_dir: Path, config: ExperimentConfig, outcomes: Sequence[EpisodeOutcome]
) -> tuple[PairedRow, ...]:
    """CSV 4개를 쓰고 쌍 비교 결과를 돌려준다. 완료한 에피소드만 지표에 들어간다.

    - `agents.csv`: Agent × 에피소드 한 줄. `seat`는 1부터(`agent_01`이 좌석 1, DD-16).
    - `episodes.csv`: 에피소드 한 줄(실패도 포함, 지표는 빈 칸).
    - `summary_by_policy.csv`: lineup × 정책 × 지표 한 줄(긴 형식).
    - `paired.csv`: 비교 × 지표 한 줄.
    """
    name = config.name
    completed = [o for o in outcomes if o.summary is not None]

    agent_rows: list[list[object]] = []
    groups: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for outcome in completed:
        assert outcome.summary is not None
        plan = outcome.plan
        for seat, agent in enumerate(_agent_rows(outcome.summary), start=1):
            policy_id = agent.get("policy_id")
            agent_rows.append(
                [
                    name,
                    plan.lineup,
                    plan.rotation,
                    plan.seed,
                    seat,
                    agent.get("agent_id"),
                    policy_id,
                ]
                + [agent.get(m) for m in AGENT_METRICS]
            )
            groups.setdefault((plan.lineup, str(policy_id)), []).append(agent)
    _write_csv(
        exp_dir / AGENTS_CSV,
        ["experiment", "lineup", "rotation", "seed", "seat", "agent_id", "policy_id"]
        + list(AGENT_METRICS),
        agent_rows,
    )

    episode_rows: list[list[object]] = []
    for outcome in outcomes:
        plan = outcome.plan
        episode = {} if outcome.summary is None else _episode_row(outcome.summary)
        episode_rows.append(
            [
                name,
                plan.episode_id,
                plan.lineup,
                plan.rotation,
                plan.seed,
                ",".join(plan.policies),
                outcome.status,
            ]
            + [episode.get(m) for m in EPISODE_METRICS]
        )
    _write_csv(
        exp_dir / EPISODES_CSV,
        ["experiment", "episode", "lineup", "rotation", "seed", "policies", "status"]
        + list(EPISODE_METRICS),
        episode_rows,
    )

    # lineup은 설정 순, 정책은 그 lineup에 처음 나오는 순.
    summary_rows: list[list[object]] = []
    for lineup in config.lineups:
        for policy_id in dict.fromkeys(lineup.policies):
            rows = groups.get((lineup.id, policy_id), [])
            for metric in NUMERIC_AGENT_METRICS:
                values = [
                    v
                    for v in (row.get(metric) for row in rows)
                    if isinstance(v, int | float) and not isinstance(v, bool)
                ]
                summary_rows.append([name, lineup.id, policy_id, metric] + _describe(values))
    _write_csv(
        exp_dir / SUMMARY_CSV,
        ["experiment", "lineup", "policy_id", "metric", "n", "mean", "std", "median", "min", "max"],
        summary_rows,
    )

    paired = _paired(config, outcomes)
    _write_csv(
        exp_dir / PAIRED_CSV,
        [
            "experiment",
            "a",
            "b",
            "metric",
            "n",
            "mean_a",
            "mean_b",
            "mean_diff",
            "std_diff",
            "b_greater",
            "ties",
            "b_less",
            "sign_test_p",
        ],
        [
            [
                name,
                row.comparison.a,
                row.comparison.b,
                row.metric,
                row.stats.n,
                row.stats.mean_a,
                row.stats.mean_b,
                row.stats.mean_diff,
                row.stats.std_diff,
                row.stats.b_greater,
                row.stats.ties,
                row.stats.b_less,
                row.stats.sign_test_p,
            ]
            for row in paired
        ],
    )
    return paired


def _paired(config: ExperimentConfig, outcomes: Sequence[EpisodeOutcome]) -> tuple[PairedRow, ...]:
    """시드별 회전 평균으로 짝을 만든다. 회전 중 하나라도 실패한 시드는 뺀다."""
    expected = {x.id: len(seat_rotations(x.policies, config.rotate_seats)) for x in config.lineups}
    values: dict[tuple[str, int], list[dict[str, Fraction]]] = {}
    for outcome in outcomes:
        if outcome.summary is not None:
            key = (outcome.plan.lineup, outcome.plan.seed)
            values.setdefault(key, []).append(episode_values(outcome.summary))

    def seed_mean(lineup: str, seed: int, metric: str) -> Fraction | None:
        episodes = values.get((lineup, seed), [])
        if len(episodes) != expected[lineup]:
            return None
        return sum((e[metric] for e in episodes), Fraction(0)) / len(episodes)

    rows: list[PairedRow] = []
    for comparison in config.comparisons:
        for metric in comparison.metrics:
            pairs: list[tuple[Fraction, Fraction]] = []
            for seed in config.seeds:
                a = seed_mean(comparison.a, seed, metric)
                b = seed_mean(comparison.b, seed, metric)
                if a is not None and b is not None:
                    pairs.append((a, b))
            rows.append(PairedRow(comparison, metric, paired_stats(pairs)))
    return tuple(rows)
