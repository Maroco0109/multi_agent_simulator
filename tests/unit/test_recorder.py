"""F08 실행 기록 인수 테스트 T-F08-01~04·06과 기록기 계약.

T-F08-05(결정론, 하위 프로세스 두 개)는 `tests/integration/test_recorder_determinism.py`에 있다.
"""

import json
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO

import pytest

import mas_sandbox.cli as cli_module
import mas_sandbox.core.engine as engine_module
import mas_sandbox.telemetry.recorder as recorder_module
import mas_sandbox.telemetry.schema as schema_module
from mas_sandbox.cli import main
from mas_sandbox.core.actions import Action
from mas_sandbox.core.canonical import canonical_json, sha256_hex, state_to_canonical, static_hash
from mas_sandbox.core.engine import TickResult
from mas_sandbox.core.models import Direction, WorldSpec, WorldState
from mas_sandbox.core.observation import Observation
from mas_sandbox.policies import GreedyPolicy, PolicyDecision, RandomPolicy
from mas_sandbox.runner import EpisodeResult, EpisodeRunner, TickFrame
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.telemetry import SCHEMA_VERSION, RunRecorder, make_run_id

ROOT = Path(__file__).resolve().parents[2]
RGG = ["random", "greedy", "greedy"]
FILES = {"manifest.json", "initial_state.json", "events.jsonl", "summary.json"}
NOW = datetime(2026, 12, 16, 3, 4, 5, tzinfo=UTC)
RUN_ID = "20261216-030405_resource_race_s42"
RUN = ["run", "--scenario", "resource_race", "--seed", "42", "--policies", "random,greedy,greedy"]

MANIFEST_KEYS = {
    "schema_version",
    "run_id",
    "created_at",
    "engine_version",
    "git_commit",
    "git_dirty",
    "python_version",
    "platform",
    "scenario",
    "map_sha256",
    "seed",
    "policy_seed",
    "lineup",
    "record_observations",
    "status",
    "error",
}
EVENT_KEYS = [
    "schema_version",
    "tick",
    "priority",
    "agents",
    "resource_changes",
    "state",
    "checksum",
    "terminated",
    "termination_reason",
]
AGENT_KEYS = [
    "agent_id",
    "policy_id",
    "requested_action",
    "submitted_action",
    "fallback",
    "applied_action",
    "outcome",
    "position_before",
    "position_after",
    "energy_before",
    "energy_after",
    "inventory_before",
    "inventory_after",
    "status_after",
    "collected",
    "reason_summary",
    "metadata",
    "latency_ns",
]


@pytest.fixture
def config() -> ScenarioConfig:
    return load_scenario_config(ROOT / "configs" / "resource_race.toml")


@pytest.fixture
def in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--scenario ID`는 현재 디렉터리의 `configs/<ID>.toml`이고, run_id 시각은 `NOW`로 고정한다."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(cli_module, "_now", lambda: NOW)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="ascii"))


def read_events(run_dir: Path) -> list[dict[str, Any]]:
    text = (run_dir / "events.jsonl").read_text(encoding="ascii")
    if not text:
        return []
    assert text.endswith("\n")
    return [json.loads(line) for line in text[:-1].split("\n")]


def record(
    config: ScenarioConfig,
    run_dir: Path,
    *,
    seed: int = 42,
    lineup: list[str] = RGG,
    record_observations: bool = True,
) -> tuple[EpisodeRunner, EpisodeResult]:
    recorder = RunRecorder(run_dir, record_observations=record_observations, created_at=NOW)
    runner = EpisodeRunner(config, seed, lineup, listeners=[recorder])
    return runner, runner.run()


def test_normal_recording(config: ScenarioConfig, tmp_path: Path) -> None:
    """T-F08-01: 파일 4개, manifest `completed`, events 줄 수 = ticks_run, Tick 1..N 연속, 각 줄
    `checksum` = 그 줄 `state`의 `canonical_json` SHA-256."""
    run_dir = tmp_path / "out" / "run"
    runner, result = record(config, run_dir)

    assert {p.name for p in run_dir.iterdir()} == FILES  # 임시 파일(.tmp)이 남지 않는다
    manifest = read_json(run_dir / "manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["error"] is None

    events = read_events(run_dir)
    assert len(events) == result.ticks_run
    assert [e["tick"] for e in events] == list(range(1, result.ticks_run + 1))
    for event in events:
        assert list(event)[: len(EVENT_KEYS)] == EVENT_KEYS
        assert event["schema_version"] == SCHEMA_VERSION
        assert event["checksum"] == sha256_hex(canonical_json(event["state"]))
        assert event["state"]["tick"] == event["tick"]
    assert [e["checksum"] for e in events] == list(result.checksums)
    assert [e["terminated"] for e in events] == [False] * (len(events) - 1) + [True]
    assert events[-1]["termination_reason"] == result.termination_reason

    summary = read_json(run_dir / "summary.json")
    metrics = summary.pop("metrics")  # F09 지표는 test_metrics.py가 본다. 여기서는 위치만 확인.
    assert list(metrics) == ["episode", "agents"]
    assert summary == {
        "schema_version": SCHEMA_VERSION,
        "status": "completed",
        "termination_reason": result.termination_reason,
        "ticks_run": result.ticks_run,
        "final_checksum": result.final_checksum,
        "agents": [
            {
                "agent_id": a.agent_id,
                "policy_id": a.policy_id,
                "status": a.status.name,
                "inventory": a.inventory,
                "score": a.score,
                "survival_ticks": a.survival_ticks,
            }
            for a in result.agents
        ],
    }
    assert summary["final_checksum"] == events[-1]["checksum"]


def test_initial_state_matches_runner(config: ScenarioConfig, tmp_path: Path) -> None:
    """`initial_state.json`: tick 0 정규화 상태와 체크섬, 공개 규칙, 고른 탈출구만 `E`인 격자."""
    runner = EpisodeRunner(config, 42, RGG)
    spec_hash = static_hash(runner.spec)
    initial = runner.state
    record(config, tmp_path / "run")

    doc = read_json(tmp_path / "run" / "initial_state.json")
    assert list(doc) == [
        "schema_version",
        "spec",
        "public_rules",
        "static_hash",
        "state",
        "checksum",
    ]
    assert doc["static_hash"] == spec_hash
    assert doc["state"] == state_to_canonical(spec_hash, initial)
    assert doc["checksum"] == sha256_hex(canonical_json(doc["state"]))
    assert doc["public_rules"] == runner.public_rules.to_dict()
    assert doc["spec"]["agent_ids"] == ["agent_01", "agent_02", "agent_03"]
    assert doc["spec"]["collision_seed"] == runner.spec.collision_seed
    assert doc["spec"]["rules"]["max_ticks"] == 200
    grid = doc["spec"]["grid"]
    assert len(grid) == runner.spec.grid.height
    assert all(len(row) == runner.spec.grid.width for row in grid)
    assert set("".join(grid)) == {"#", ".", "E"}  # 시작점 숫자는 없다
    assert "".join(grid).count("E") == config.exit_count  # 고르지 않은 후보는 빈 칸


def test_event_fields_cover_fallback_metadata_and_collection(
    config: ScenarioConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """fallback이면 requested `None`·submitted WAIT·fallback 이유, metadata는 키 순, 수집은
    `collected`와 `resource_changes`에 남는다. 짝 없는 서로게이트도 ASCII 파일로 기록된다."""

    def broken(self: RandomPolicy, observation: Observation) -> PolicyDecision:
        raise ValueError("bad")

    original = GreedyPolicy.decide

    def annotated(self: GreedyPolicy, observation: Observation) -> PolicyDecision:
        decision = original(self, observation)
        return PolicyDecision(
            decision.action, f"{decision.reason_summary} \ud800", {"z": 1, "a": "값", "m": True}
        )

    monkeypatch.setattr(RandomPolicy, "decide", broken)
    monkeypatch.setattr(GreedyPolicy, "decide", annotated)
    _, result = record(config, tmp_path / "run")
    events = read_events(tmp_path / "run")

    first = events[0]["agents"]
    assert [a["agent_id"] for a in first] == ["agent_01", "agent_02", "agent_03"]
    assert all(list(a) == AGENT_KEYS for e in events for a in e["agents"])
    random_agent = first[0]
    assert random_agent["requested_action"] is None
    assert random_agent["submitted_action"] == {"type": "WAIT"}
    assert random_agent["fallback"] == {"reason": "POLICY_ERROR", "detail": "ValueError: bad"}
    assert random_agent["reason_summary"] is None
    assert random_agent["metadata"] == {}
    greedy_agent = first[1]
    assert greedy_agent["fallback"] is None
    assert greedy_agent["requested_action"] == greedy_agent["submitted_action"]
    assert list(greedy_agent["metadata"]) == ["a", "m", "z"]
    assert greedy_agent["metadata"] == {"a": "값", "m": True, "z": 1}
    assert greedy_agent["reason_summary"].endswith(" \ud800")
    assert isinstance(greedy_agent["latency_ns"], int) and greedy_agent["latency_ns"] >= 0

    collections = [(e, a) for e in events for a in e["agents"] if a["collected"] is not None]
    assert collections, "Greedy가 한 번도 수집하지 않으면 이 테스트는 수집 기록을 검사하지 못한다"
    for event, agent in collections:
        assert agent["outcome"] == "SUCCESS"
        assert agent["applied_action"] == {"type": "COLLECT"}
        changes = [c for c in event["resource_changes"] if c["position"] == agent["position_after"]]
        assert len(changes) == 1
        assert changes[0]["type"] == agent["collected"]
        assert changes[0]["amount_after"] == changes[0]["amount_before"] - 1
    assert sum(len(e["resource_changes"]) for e in events) == len(collections)
    assert result.agents[0].inventory == 0  # 계속 WAIT한 random은 아무것도 얻지 못했다


def test_failed_action_keeps_submitted_and_applied_apart(
    config: ScenarioConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실패한 행동은 `submitted_action`이 낸 행동, `applied_action`이 WAIT이다. F10은
    `submitted_action`으로 엔진을 다시 돌려 충돌 해소까지 검증하므로 둘이 섞이면 안 된다."""

    def north(self: RandomPolicy, observation: Observation) -> PolicyDecision:
        return PolicyDecision(Action.move(Direction.N))

    monkeypatch.setattr(RandomPolicy, "decide", north)
    record(config, tmp_path / "run")

    entries = [
        a for e in read_events(tmp_path / "run") for a in e["agents"] if a["agent_id"] == "agent_01"
    ]
    # agent_01은 (2, 2)에서 출발한다. 두 번 북쪽으로 간 뒤에는 맵 밖으로 나가려 한다.
    assert [a["outcome"] for a in entries[:4]] == [
        "SUCCESS",
        "SUCCESS",
        "OUT_OF_BOUNDS",
        "OUT_OF_BOUNDS",
    ]
    for entry in entries[2:]:
        assert entry["requested_action"] == {"type": "MOVE", "direction": "N"}
        assert entry["submitted_action"] == {"type": "MOVE", "direction": "N"}
        assert entry["applied_action"] == {"type": "WAIT"}
        assert entry["position_before"] == entry["position_after"] == [2, 0]


def test_failure_is_recorded(
    in_repo: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-F08-02: 엔진 `step`이 Tick 5에서 예외 → manifest `failed`, summary `last_tick: 4`,
    events 4줄, CLI 종료 코드 1."""
    original = engine_module.step

    def failing(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
        if state.tick == 4:
            raise RuntimeError("boom")
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing)

    assert main([*RUN, "--out", str(tmp_path)]) == 1
    run_dir = tmp_path / RUN_ID
    assert {p.name for p in run_dir.iterdir()} == FILES
    error = {"type": "RuntimeError", "message": "boom"}
    manifest = read_json(run_dir / "manifest.json")
    assert manifest["status"] == "failed"
    assert manifest["error"] == error
    assert read_json(run_dir / "summary.json") == {
        "schema_version": SCHEMA_VERSION,
        "status": "failed",
        "error": error,
        "last_tick": 4,
    }
    assert [e["tick"] for e in read_events(run_dir)] == [1, 2, 3, 4]
    captured = capsys.readouterr()
    assert "실행 중 오류 (tick 4): RuntimeError: boom" in captured.err
    assert f"run: 기록 {run_dir}" in captured.err
    assert captured.out == ""


class FailsOnTick:
    """기록기 뒤에 붙어 `tick`번째 `on_tick`에서 실패하는 리스너."""

    def __init__(self, tick: int) -> None:
        self.tick = tick

    def on_start(self, runner: EpisodeRunner) -> None:
        pass

    def on_tick(self, frame: TickFrame) -> None:
        if frame.result.tick == self.tick:
            raise RuntimeError("listener")

    def on_end(self, result: EpisodeResult) -> None:
        pass

    def on_error(self, error: BaseException, last_tick: int) -> None:
        pass


def test_failed_record_keeps_exactly_last_tick_lines(
    config: ScenarioConfig, tmp_path: Path
) -> None:
    """다른 리스너가 Tick 3의 `on_tick`에서 실패하면 기록기는 이미 3번째 줄을 썼지만 Runner의
    `last_tick`은 2다. 실패 기록은 events를 `last_tick`까지로 잘라 summary와 맞춘다."""
    recorder = RunRecorder(tmp_path / "run", record_observations=False)
    runner = EpisodeRunner(config, 42, RGG, listeners=[recorder, FailsOnTick(3)])

    with pytest.raises(RuntimeError, match="listener"):
        runner.run()
    assert [e["tick"] for e in read_events(tmp_path / "run")] == [1, 2]
    assert read_json(tmp_path / "run" / "summary.json")["last_tick"] == 2


class FlakyEvents:
    """events 파일을 감싸 Tick 3의 줄에서 쓰기를 망가뜨린다.

    - `interrupt-flush`: 쓰기는 버퍼에 들어갔는데 flush 전에 Ctrl-C가 온다.
    - `partial-write`: 줄의 앞 절반만 디스크에 쓰고 디스크가 찬다.
    - `disk-full`: flush가 실패하고 닫을 때도 실패한다(그래도 실패 기록은 남아야 한다).
    """

    def __init__(self, inner: BinaryIO, mode: str) -> None:
        self.inner = inner
        self.mode = mode
        self.lines = 0

    def write(self, data: bytes) -> int:
        self.lines += 1
        if self.lines == 3 and self.mode == "partial-write":
            self.inner.write(data[: len(data) // 2])
            self.inner.flush()
            raise OSError(28, "No space left on device")
        return self.inner.write(data)

    def flush(self) -> None:
        if self.lines == 3 and self.mode == "interrupt-flush":
            self.mode = "done"
            raise KeyboardInterrupt
        if self.lines == 3 and self.mode == "disk-full":
            raise OSError(28, "No space left on device")
        self.inner.flush()

    def close(self) -> None:
        self.inner.close()  # 버퍼에 남은 Tick 3의 줄이 디스크에 닿는다
        if self.mode == "disk-full":
            raise OSError(28, "No space left on device")


@pytest.mark.parametrize("mode", ["interrupt-flush", "partial-write", "disk-full"])
def test_broken_line_is_not_left_in_failed_record(
    config: ScenarioConfig, tmp_path: Path, mode: str
) -> None:
    """쓰다 만 Tick 3의 줄은 실패 기록에 남지 않는다: events 2줄, `last_tick` 2, 모든 줄이 JSON."""
    recorder = RunRecorder(tmp_path / "run", record_observations=False)
    runner = EpisodeRunner(config, 42, RGG, listeners=[recorder])
    runner.start()
    assert recorder._events is not None
    recorder._events = FlakyEvents(recorder._events, mode)  # type: ignore[assignment]

    with pytest.raises((KeyboardInterrupt, OSError)):
        runner.run()
    assert [e["tick"] for e in read_events(tmp_path / "run")] == [1, 2]
    summary = read_json(tmp_path / "run" / "summary.json")
    assert (summary["status"], summary["last_tick"]) == ("failed", 2)
    assert read_json(tmp_path / "run" / "manifest.json")["status"] == "failed"


def test_start_write_failure_removes_the_new_directory(
    in_repo: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """디렉터리를 만든 뒤 시작 파일 쓰기가 실패하면 방금 만든 디렉터리를 지운다(반쪽 기록이 표시
    없이 남지 않게). 입력 오류가 아니라 실행 환경 문제라 종료 코드 1이다."""
    original = recorder_module._write_document

    def failing(path: Path, document: object) -> None:
        if path.name == "initial_state.json":
            raise OSError(28, "No space left on device")
        original(path, document)

    monkeypatch.setattr(recorder_module, "_write_document", failing)

    assert main([*RUN, "--out", str(tmp_path / "runs")]) == 1
    assert list((tmp_path / "runs").iterdir()) == []
    assert "기록 시작 중 오류: OSError" in capsys.readouterr().err


def test_interrupted_run_is_recorded_as_failed(config: ScenarioConfig, tmp_path: Path) -> None:
    """Ctrl-C(KeyboardInterrupt)로 끊은 실행도 실패로 남는다(F07 리스너 계약)."""
    original = engine_module.step

    def interrupted(
        spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]
    ) -> TickResult:
        if state.tick == 2:
            raise KeyboardInterrupt
        return original(spec, state, actions)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine_module, "step", interrupted)
        with pytest.raises(KeyboardInterrupt):
            record(config, tmp_path / "run")

    summary = read_json(tmp_path / "run" / "summary.json")
    assert summary["status"] == "failed"
    assert summary["error"]["type"] == "KeyboardInterrupt"
    assert summary["last_tick"] == 2
    assert read_json(tmp_path / "run" / "manifest.json")["status"] == "failed"
    assert len(read_events(tmp_path / "run")) == 2


def test_existing_run_directory_is_left_untouched(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-F08-03: 같은 run_id 디렉터리가 있으면 종료 코드 2, 기존 파일 내용 그대로."""
    assert main([*RUN, "--out", str(tmp_path)]) == 0
    run_dir = tmp_path / RUN_ID
    before = {p.name: p.read_bytes() for p in run_dir.iterdir()}
    assert set(before) == FILES
    capsys.readouterr()

    assert main([*RUN, "--out", str(tmp_path), "--no-record-observations"]) == 2
    captured = capsys.readouterr()
    assert f"기록 디렉터리가 이미 있다: {run_dir}" in captured.err
    assert captured.out == ""
    assert {p.name: p.read_bytes() for p in run_dir.iterdir()} == before
    assert [p.name for p in tmp_path.iterdir()] == [RUN_ID]


def test_existing_unrelated_directory_is_left_untouched(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-F08-03: 기록이 아닌 내용의 디렉터리도 그대로 둔다(manifest 등을 만들지 않는다)."""
    run_dir = tmp_path / RUN_ID
    run_dir.mkdir()
    (run_dir / "keep.txt").write_text("keep", encoding="utf-8")

    assert main([*RUN, "--out", str(tmp_path)]) == 2
    assert [p.name for p in run_dir.iterdir()] == ["keep.txt"]
    assert (run_dir / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert "기록 디렉터리가 이미 있다" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--no-record-observations", "--record-observations", None])
def test_observation_recording_option(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str | None
) -> None:
    """T-F08-04: `--no-record-observations`면 어떤 줄에도 `observations` 키가 없다. 기본(켜짐)이면
    모든 줄에 그 Tick을 ACTIVE로 시작한 Agent의 관측이 있다."""
    argv = [*RUN, "--out", str(tmp_path)] + ([flag] if flag else [])
    assert main(argv) == 0
    run_dir = tmp_path / RUN_ID
    events = read_events(run_dir)
    expected = flag != "--no-record-observations"

    manifest = read_json(run_dir / "manifest.json")
    assert manifest["record_observations"] is expected
    # run_id와 created_at은 CLI가 한 번 읽은 같은 시각에서 나온다.
    assert (manifest["run_id"], manifest["created_at"]) == (RUN_ID, NOW.isoformat())
    assert all(("observations" in e) is expected for e in events)
    if expected:
        for event in events:
            active = [a["agent_id"] for a in event["agents"]]
            assert list(event["observations"]) == active
            for agent_id, observation in event["observations"].items():
                assert observation["tick"] == event["tick"]
                assert observation["self_state"]["agent_id"] == agent_id
    assert f"기록 {run_dir}" in capsys.readouterr().out


def test_observations_are_the_ones_policies_received(
    config: ScenarioConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """기록된 관측은 정책이 그 Tick에 받은 관측의 `to_dict()`와 같다."""
    seen: dict[tuple[int, str], dict[str, object]] = {}
    original = GreedyPolicy.decide

    def spying(self: GreedyPolicy, observation: Observation) -> PolicyDecision:
        seen[(observation.tick, observation.self_state.agent_id)] = observation.to_dict()
        return original(self, observation)

    monkeypatch.setattr(GreedyPolicy, "decide", spying)
    record(config, tmp_path / "run")

    recorded = {
        (e["tick"], agent_id): obs
        for e in read_events(tmp_path / "run")
        for agent_id, obs in e["observations"].items()
        if agent_id != "agent_01"
    }
    assert len(seen) > 100
    assert recorded == seen


def test_manifest_has_exactly_the_documented_keys(
    config: ScenarioConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F08-06: manifest 최상위 키 집합이 설계 문서 목록과 정확히 같다. 환경 변수 값은 어떤
    파일에도 들어가지 않는다."""
    probe = "mas-sandbox-env-probe-7f3a"
    monkeypatch.setenv("MAS_SANDBOX_TEST_SECRET", probe)
    runner, _ = record(config, tmp_path / "run")

    manifest = read_json(tmp_path / "run" / "manifest.json")
    assert set(manifest) == MANIFEST_KEYS
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["run_id"] == "run"
    assert manifest["created_at"] == "2026-12-16T03:04:05+00:00"
    assert manifest["engine_version"] == "0.1.0"
    assert manifest["git_commit"] is None or len(manifest["git_commit"]) in (40, 64)
    assert manifest["git_dirty"] in (None, True, False)
    assert manifest["scenario"] == config.to_dict()
    assert manifest["map_sha256"] == config.map_sha256
    assert (manifest["seed"], manifest["policy_seed"]) == (42, 42)
    assert manifest["lineup"] == [
        {
            "agent_id": agent_id,
            "policy_id": policy.policy_id,
            "policy_version": policy.version,
            "params": dict(policy.params),
        }
        for agent_id, policy in runner.policies.items()
    ]
    assert manifest["lineup"][1]["params"] == {
        "low_energy": 30,
        "return_loot": 3,
        "critical_energy": 20,
    }
    for path in (tmp_path / "run").iterdir():
        assert probe not in path.read_text(encoding="ascii")


def test_progress_is_readable_before_the_episode_ends(
    config: ScenarioConfig, tmp_path: Path
) -> None:
    """실행 중에는 manifest가 `running`이고, 끝난 Tick까지 events를 읽을 수 있다(매 줄 flush)."""
    run_dir = tmp_path / "run"
    recorder = RunRecorder(run_dir, record_observations=False)
    runner = EpisodeRunner(config, 42, RGG, listeners=[recorder])
    runner.start()
    assert {p.name for p in run_dir.iterdir()} == {
        "manifest.json",
        "initial_state.json",
        "events.jsonl",
    }
    assert read_events(run_dir) == []

    runner.step()
    runner.step()
    assert read_json(run_dir / "manifest.json")["status"] == "running"
    assert [e["tick"] for e in read_events(run_dir)] == [1, 2]
    assert not (run_dir / "summary.json").exists()
    recorder.close()
    recorder.close()  # 여러 번 불러도 된다


def test_no_record_writes_nothing(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*RUN, "--out", str(tmp_path / "runs"), "--no-record"]) == 0
    assert not (tmp_path / "runs").exists()
    assert "기록 " not in capsys.readouterr().out


def test_input_errors_create_no_run_directory(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """입력 오류(정책 수 등)는 기록 디렉터리를 만들기 전에 끝난다."""
    argv = ["run", "--scenario", "resource_race", "--seed", "42", "--policies", "greedy,greedy"]
    assert main([*argv, "--out", str(tmp_path / "runs")]) == 2
    assert not (tmp_path / "runs").exists()


def test_recorder_requires_start_and_single_use(config: ScenarioConfig, tmp_path: Path) -> None:
    recorder = RunRecorder(tmp_path / "run", record_observations=False)
    runner = EpisodeRunner(config, 42, RGG)
    frame = EpisodeRunner(config, 42, RGG).step()

    with pytest.raises(RuntimeError, match="시작하지 않았거나"):
        recorder.on_tick(frame)
    recorder.on_error(RuntimeError("x"), 0)  # 시작 전 실패 알림은 무시한다
    assert not (tmp_path / "run").exists()

    recorder.on_start(runner)
    with pytest.raises(RuntimeError, match="이미 시작한"):
        recorder.on_start(runner)
    recorder.on_error(RuntimeError("x"), 0)
    recorder.on_error(RuntimeError("again"), 0)  # 이미 끝난 기록은 다시 쓰지 않는다
    assert read_json(tmp_path / "run" / "summary.json")["error"]["message"] == "x"
    with pytest.raises(RuntimeError, match="시작하지 않았거나"):
        recorder.on_tick(frame)


def test_unprintable_error_message_is_still_recorded(
    config: ScenarioConfig, tmp_path: Path
) -> None:
    class Unprintable(Exception):
        def __str__(self) -> str:
            raise RuntimeError("no message")

    recorder = RunRecorder(tmp_path / "run", record_observations=False)
    recorder.on_start(EpisodeRunner(config, 42, RGG))
    recorder.on_error(Unprintable(), 0)

    assert read_json(tmp_path / "run" / "summary.json")["error"] == {
        "type": "Unprintable",
        "message": "<메시지를 읽을 수 없음>",
    }


# run_id와 git 정보 ---------------------------------------------------------------


def test_make_run_id_format() -> None:
    assert make_run_id("resource_race", 42, NOW) == RUN_ID
    kst = timezone(timedelta(hours=9))
    assert make_run_id("resource_race", 0, datetime(2026, 12, 16, 12, 4, 5, tzinfo=kst)) == (
        "20261216-030405_resource_race_s0"
    )


@pytest.mark.parametrize(
    ("scenario", "seed", "now", "message"),
    [
        ("resource_race", 42, datetime(2026, 12, 16), "시간대가 있는"),
        ("../x", 42, NOW, "시나리오 이름"),
        ("Resource", 42, NOW, "시나리오 이름"),
        ("", 42, NOW, "시나리오 이름"),
        ("resource_race", -1, NOW, "시드"),
        ("resource_race", 1 << 63, NOW, "시드"),
        ("resource_race", True, NOW, "시드"),
    ],
)
def test_make_run_id_rejects_bad_input(
    scenario: str, seed: int, now: datetime, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        make_run_id(scenario, seed, now)


def test_recorder_rejects_naive_created_at(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="시간대가 있는"):
        RunRecorder(tmp_path, record_observations=False, created_at=datetime(2026, 12, 16))


def test_git_revision_is_none_without_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("git")

    recorder_module.git_revision.cache_clear()
    monkeypatch.setattr(subprocess, "run", missing)
    try:
        assert recorder_module.git_revision() == (None, None)
    finally:
        recorder_module.git_revision.cache_clear()


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="git 저장소에서만 확인할 수 있다")
def test_git_revision_reads_this_repository() -> None:
    recorder_module.git_revision.cache_clear()
    commit, dirty = recorder_module.git_revision()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert commit == head
    assert isinstance(dirty, bool)


def test_metrics_failure_leaves_failed_record(
    config: ScenarioConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`on_end`의 지표 계산(F09)이 실패해도 기록이 `running`으로 남지 않는다. Runner는 `on_end`
    실패를 `on_error`로 알리지 않으므로 기록기가 스스로 실패 기록을 쓰고 예외를 다시 낸다."""

    def failing(*args: object) -> dict[str, object]:
        raise ValueError("metrics boom")

    monkeypatch.setattr(schema_module, "compute_metrics", failing)
    run_dir = tmp_path / "run"
    runner = EpisodeRunner(
        config, 42, ["random", "greedy", "greedy"],
        listeners=[RunRecorder(run_dir, record_observations=False)],
    )  # fmt: skip
    with pytest.raises(ValueError, match="metrics boom"):
        runner.run()

    assert runner.result is not None  # 에피소드 자체는 끝났다. 실패한 것은 기록의 마무리다.
    ticks = runner.result.ticks_run
    manifest = read_json(run_dir / "manifest.json")
    assert manifest["status"] == "failed"
    assert manifest["error"] == {"type": "ValueError", "message": "metrics boom"}
    summary = read_json(run_dir / "summary.json")
    assert (summary["status"], summary["last_tick"]) == ("failed", ticks)
    assert len(read_events(run_dir)) == ticks
