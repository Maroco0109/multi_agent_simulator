"""실행 기록기(F08, PLAN §8.1·§15, DD-20·22).

`RunRecorder`는 Runner 리스너(`TickListener`)다. 실행 하나를 `run_dir`에 이렇게 남긴다.

- `on_start`: 디렉터리를 만들고(이미 있으면 `FileExistsError`, 기존 내용은 건드리지 않는다)
  `manifest.json`(status `running`)과 `initial_state.json`을 쓴다. 쓸 내용을 디렉터리를 만들기 전에
  모두 계산해서, 준비 단계 오류로 빈 디렉터리가 남지 않게 한다.
- `on_tick`: `events.jsonl`에 한 줄을 쓰고 flush한다. 프로세스가 죽어도 마지막으로 끝난 Tick까지
  읽을 수 있다. fsync는 하지 않으므로 전원 차단까지 막지는 않는다.
- `on_end`: `summary.json`(지표 `metrics` 포함, F09)을 쓰고 manifest를 `completed`로 바꾼다.
  지표를 계산하려고 쓴 events 줄의 Agent 기록을 메모리에 들고 있다. 지표 계산이 실패하면
  `on_error`와 같은 실패 기록을 남기고 예외를 다시 낸다(`running`으로 남지 않게).
- `on_error`: events를 `last_tick`까지로 자르고 `summary.json`에 실패 정보를 쓴 뒤 manifest를
  `failed`로 바꾼다. 자르는 이유: 다른 리스너가 같은 Tick의 `on_tick`에서 실패했거나(이 기록기는
  이미 그 줄을 썼다), 쓰기와 flush 사이에 Ctrl-C가 왔거나, 디스크가 차서 반쯤 쓴 줄이 남았을 수
  있다. 실패 기록의 events 줄 수는 항상 `last_tick`이다.

manifest·요약은 임시 파일에 쓴 뒤 `os.replace`로 바꿔 끼운다. 읽는 쪽은 언제 읽어도 완성된 파일을
본다. manifest를 맨 마지막에 바꾸므로 status가 `completed`·`failed`면 나머지 파일도 끝난 상태다.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import BinaryIO

import mas_sandbox
from mas_sandbox.core.canonical import JsonValue, canonical_json, static_hash
from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.rng import SEED_LIMIT
from mas_sandbox.core.transport import TransportSpec, TransportState
from mas_sandbox.runner import EpisodeResult, EpisodeRunner, TickFrame
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.scenarios.config import ScoreWeights
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.telemetry import cooperation_log as co_log
from mas_sandbox.telemetry.cooperation_log import CooperationRun
from mas_sandbox.telemetry.schema import (
    SCHEMA_VERSION,
    completed_summary,
    dumps_document,
    dumps_line,
    error_to_dict,
    event_to_dict,
    failed_summary,
    initial_state_to_dict,
)

MANIFEST = "manifest.json"
INITIAL_STATE = "initial_state.json"
EVENTS = "events.jsonl"
SUMMARY = "summary.json"

_SCENARIO_NAME = re.compile(r"[a-z0-9_]+")
"""run_id에 넣을 수 있는 시나리오 이름. 경로 구분자나 `..`가 디렉터리 이름에 들어가지 않게 한다."""

_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_GIT_TIMEOUT = 10


def _utc(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError(f"시간대가 있는 datetime이어야 한다: {now!r}")
    return now.astimezone(UTC)


def make_run_id(scenario: str, seed: int, now: datetime) -> str:
    """`<UTC YYYYMMDD-HHMMSS>_<scenario>_s<seed>`(DD-22).

    `now`는 시간대가 있어야 하고 UTC로 바꿔 쓴다. 시각이 초 단위라 같은 실행을 1초 안에 두 번 하면
    같은 id가 나온다. 테스트는 `now`를 주입하거나 기록 위치(`--out`)를 다르게 준다.
    """
    if not _SCENARIO_NAME.fullmatch(scenario):
        raise ValueError(f"시나리오 이름은 영문 소문자·숫자·밑줄이어야 한다: {scenario!r}")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < SEED_LIMIT:
        raise ValueError(f"시드는 0 이상 2^63 미만의 int여야 한다: {seed!r}")
    return f"{_utc(now):%Y%m%d-%H%M%S}_{scenario}_s{seed}"


def _git(*args: str) -> str:
    # 엔진 코드가 있는 위치의 저장소를 본다(현재 디렉터리가 아니라). 사용자의 git 작업과 잠금을
    # 다투지 않도록 index를 갱신하지 않는다(`--no-optional-locks`).
    return subprocess.run(
        ["git", "--no-optional-locks", *args],
        cwd=Path(mas_sandbox.__file__).resolve().parent,
        capture_output=True,
        text=True,
        check=True,
        timeout=_GIT_TIMEOUT,
    ).stdout


@cache
def git_revision() -> tuple[str | None, bool | None]:
    """엔진 코드의 `(commit, dirty)`. git이 없거나 저장소가 아니면 `(None, None)`.

    dirty는 추적 중인 파일의 변경과 추적하지 않는 새 파일을 모두 센다(무시된 `runs/`·`.venv/` 등은
    git이 보이지 않는다). 커밋하지 않은 새 모듈로 실행한 기록이 깨끗하다고 남지 않게 하려는 것이다.
    프로세스에서 한 번만 묻는다. 실행 중인 코드는 import한 시점의 것이고, 실험(F09)의 에피소드마다
    하위 프로세스를 띄우지 않으려는 것이다.
    """
    try:
        commit = _git("rev-parse", "HEAD").strip()
        status = _git("status", "--porcelain")
    except (OSError, subprocess.SubprocessError):
        return None, None
    if not _COMMIT.fullmatch(commit):
        return None, None
    return commit, status.strip() != ""


def _write_document(path: Path, document: object) -> None:
    """임시 파일에 쓴 뒤 `os.replace`로 바꿔 끼운다. 읽는 쪽은 반쯤 쓴 파일을 보지 않는다."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(dumps_document(document), encoding="ascii", newline="\n")
    os.replace(temporary, path)


class RunRecorder:
    """실행 하나를 `run_dir`에 기록하는 Runner 리스너. 기록기 하나는 실행 하나에만 쓴다.

    `created_at`을 주지 않으면 `on_start` 시각(UTC)을 쓴다. CLI는 run_id를 만든 시각을 넘겨 둘이
    같은 순간을 가리키게 한다. 에피소드가 끝나기 전에 Runner를 버리면 `close()`로 이벤트 파일을
    닫는다(manifest는 `running`으로 남는다).

    `on_start`가 디렉터리를 만든 뒤 파일 쓰기에서 실패하면 그 디렉터리를 지우고 예외를 다시 낸다.
    `exist_ok=False`로 방금 만든 디렉터리라 다른 내용이 없다. 시작하지 못한 리스너는 `on_error`를
    받지 않으므로(F07 리스너 계약) 지우지 않으면 아무 표시 없는 반쪽 기록이 남는다.
    """

    def __init__(
        self, run_dir: Path, *, record_observations: bool, created_at: datetime | None = None
    ) -> None:
        self.run_dir = Path(run_dir)
        self.record_observations = record_observations
        self._created_at = None if created_at is None else _utc(created_at)
        self._manifest: dict[str, JsonValue] | None = None
        self._static_hash = ""
        self._events: BinaryIO | None = None
        self._line_ends: list[int] = []
        """`_line_ends[t - 1]`은 Tick `t`의 줄까지 쓰고 flush를 마친 events 파일의 바이트 수."""
        self._written: list[Mapping[str, object]] = []
        """쓴 events 줄의 `tick`·`agents`. `on_end`에서 지표를 계산한다(F09)."""
        self._weights = ScoreWeights()
        self._finished = False

    @property
    def run_id(self) -> str:
        return self.run_dir.name

    def _build_manifest(self, runner: EpisodeRunner) -> dict[str, JsonValue]:
        """manifest 내용(F08 "파일 내용"). 인증정보와 환경 변수는 넣지 않는다(PLAN §15)."""
        created_at = self._created_at or datetime.now(UTC)
        commit, dirty = git_revision()
        lineup: list[JsonValue] = []
        for agent_id in runner.spec.agent_ids:
            policy = runner.policies[agent_id]
            lineup.append(
                {
                    "agent_id": agent_id,
                    "policy_id": policy.policy_id,
                    "policy_version": policy.version,
                    "params": dict(policy.params),
                }
            )
        scenario: dict[str, JsonValue] = {
            section: dict(values) for section, values in runner.scenario.to_dict().items()
        }
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "created_at": created_at.isoformat(timespec="seconds"),
            "engine_version": mas_sandbox.__version__,
            "git_commit": commit,
            "git_dirty": dirty,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "scenario": scenario,
            "map_sha256": runner.scenario.map_sha256,
            "seed": runner.seed,
            "policy_seed": runner.policy_seed,
            "lineup": lineup,
            "record_observations": self.record_observations,
            "status": "running",
            "error": None,
        }

    def on_start(self, runner: EpisodeRunner) -> None:
        if self._manifest is not None:
            raise RuntimeError(f"이미 시작한 기록기다: {self.run_dir}")
        manifest = self._build_manifest(runner)
        spec_hash = static_hash(runner.spec)
        initial = initial_state_to_dict(runner.spec, spec_hash, runner.state, runner.public_rules)
        # 이미 있으면 FileExistsError(DD-22). 부모(`--out`)는 없으면 만든다.
        self.run_dir.mkdir(parents=True, exist_ok=False)
        try:
            _write_document(self.run_dir / MANIFEST, manifest)
            _write_document(self.run_dir / INITIAL_STATE, initial)
            self._events = (self.run_dir / EVENTS).open("xb")
        except BaseException:
            shutil.rmtree(self.run_dir, ignore_errors=True)
            raise
        self._manifest = manifest
        self._static_hash = spec_hash
        self._weights = runner.scenario.score

    def on_tick(self, frame: TickFrame) -> None:
        if self._events is None:
            raise RuntimeError(f"시작하지 않았거나 이미 끝난 기록기다: {self.run_dir}")
        # 한 줄을 다 만든 뒤에 쓴다. 직렬화가 실패해도 반쯤 쓴 줄이 남지 않는다.
        event = event_to_dict(
            frame, self._static_hash, record_observations=self.record_observations
        )
        data = (dumps_line(event) + "\n").encode("ascii")
        self._events.write(data)
        self._events.flush()
        end = self._line_ends[-1] if self._line_ends else 0
        self._line_ends.append(end + len(data))
        # 지표에는 Agent 기록만 필요하다. 상태·관측까지 들고 있으면 긴 에피소드에서 메모리가 커진다.
        self._written.append({"tick": event["tick"], "agents": event["agents"]})

    def on_end(self, result: EpisodeResult) -> None:
        if self._manifest is None or self._finished:
            raise RuntimeError(f"시작하지 않았거나 이미 끝난 기록기다: {self.run_dir}")
        try:
            summary = completed_summary(result, self._written, self._weights)
        except Exception as error:
            # Runner는 on_end 실패를 on_error로 알리지 않는다(F07 리스너 계약). 지표 계산이
            # 실패한 기록이 `running`으로 남지 않게 여기서 실패 기록을 쓴다.
            self.on_error(error, len(self._line_ends))
            raise
        self._begin_finish()
        self.close()  # flush가 실패하면 events가 끝나지 않았으므로 completed로 표시하지 않는다.
        self._write_ending("completed", summary, None)

    def on_error(self, error: BaseException, last_tick: int) -> None:
        if self._manifest is None or self._finished:
            return  # 시작하지 못했거나 이미 끝난 기록은 건드리지 않는다.
        self._begin_finish()
        try:
            self.close()
        except Exception:
            pass  # 버퍼에 남은 내용은 아래에서 어차피 잘라 낸다. 실패 기록을 남기는 것이 먼저다.
        kept = min(last_tick, len(self._line_ends))
        os.truncate(self.run_dir / EVENTS, self._line_ends[kept - 1] if kept else 0)
        self._write_ending("failed", failed_summary(error, last_tick), error_to_dict(error))

    def close(self) -> None:
        """이벤트 파일을 닫는다. 여러 번 불러도 된다."""
        events, self._events = self._events, None
        if events is not None:
            events.close()

    def _begin_finish(self) -> None:
        if self._manifest is None or self._finished:
            raise RuntimeError(f"시작하지 않았거나 이미 끝난 기록기다: {self.run_dir}")
        self._finished = True

    def _write_ending(
        self, status: str, summary: Mapping[str, object], error: dict[str, JsonValue] | None
    ) -> None:
        assert self._manifest is not None  # _begin_finish가 확인했다.
        _write_document(self.run_dir / SUMMARY, summary)
        self._manifest = {**self._manifest, "status": status, "error": error}
        _write_document(self.run_dir / MANIFEST, self._manifest)


def record_cooperation(
    directory: Path,
    spec: TransportSpec,
    initial: TransportState,
    config: CooperationConfig,
    group: str,
    departures: Mapping[int, tuple[str, ...]] | None = None,
) -> CooperationRun:
    """독립된 협력 기록 한 판을 새 디렉터리에 쓴다. 마지막 요약이 완료 표식이다."""
    team, limits = make_team(group, config, spec.seed)
    schedule = departures or {}
    if initial.tick or initial.reason or initial.pair:
        raise ValueError("협력 기록은 초기 상태에서 시작해야 한다")
    if any(
        type(t) is not int or not 1 <= t <= spec.rules.max_ticks or not set(names) <= set(team)
        for t, names in schedule.items()
    ):
        raise ValueError("잘못된 이탈 일정")
    header = {
        "schema_version": co_log.VERSION,
        "spec": asdict(spec),
        "initial": asdict(initial),
        "group": group,
        "config": asdict(config),
        "schedule": {str(t): names for t, names in schedule.items()},
    }
    checksum = run_id = co_log.digest(header)
    directory.mkdir(parents=True, exist_ok=False)
    (directory / co_log.HEADER).write_text(canonical_json(header) + "\n", encoding="utf-8")
    frames = []
    state, radio = initial, RadioState()
    with (directory / EVENTS).open("x", encoding="utf-8") as stream:
        while not state.reason:
            tick = state.tick + 1
            frame = advance(spec, state, radio, team, limits, departures=schedule.get(tick, ()))
            row = co_log.event(frame, tick, run_id, checksum)
            stream.write(canonical_json(row) + "\n")
            checksum = str(row["checksum"])
            frames.append(frame)
            state, radio = frame.state, frame.radio
    (directory / SUMMARY).write_text(
        canonical_json(co_log.summary(frames[-1], checksum)) + "\n", encoding="utf-8"
    )
    return CooperationRun(spec, tuple(frames), checksum)
