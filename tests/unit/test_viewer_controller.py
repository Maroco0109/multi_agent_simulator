"""F11 Viewer 컨트롤러 인수 테스트 T-F11-01~04와 프레임 소스·관측·이벤트 세부.

Pygame 렌더링(T-F11-05), 의존성 없음(T-F11-06), CLI `--view`는 `test_viewer_render.py`에 있다.
"""

import json
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import mas_sandbox.core.engine as engine_module
import mas_sandbox.viewer.controller as controller_module
from mas_sandbox.core.canonical import state_checksum, state_to_canonical, static_hash
from mas_sandbox.core.models import AgentStatus, GridMap, Position, Resource, ResourceType, TileType
from mas_sandbox.core.observation import build_all, build_observation
from mas_sandbox.runner import EpisodeResult, EpisodeRunner
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.telemetry import RunRecorder
from mas_sandbox.telemetry.replay import load_run, observation_at
from mas_sandbox.viewer.controller import (
    SPEEDS,
    FrameSource,
    LiveSource,
    ReplaySource,
    SourceInfo,
    ViewerController,
    ViewFrame,
    Vision,
    action_text,
    describe_events,
    vision_from_dict,
    vision_from_observation,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 9, 0, 0, tzinfo=UTC)
SEED = 42
RGG = ("random", "greedy", "greedy")
TICKS_RUN = 140
"""시드 42 RGG 에피소드의 길이(F07·F08·F10 PROGRESS와 같다)."""


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Spy:
    """프레임 소스를 감싸 내놓은 모든 프레임을 적어 둔다(한 번의 update가 여러 Tick을 진행해도)."""

    def __init__(self, source: FrameSource) -> None:
        self.source = source
        self.seen: list[ViewFrame] = []

    @property
    def info(self) -> SourceInfo:
        return self.source.info

    def current(self) -> ViewFrame:
        return self.source.current()

    def advance(self) -> ViewFrame | None:
        frame = self.source.advance()
        if frame is not None:
            self.seen.append(frame)
        return frame

    def reset(self) -> ViewFrame:
        return self.source.reset()


@pytest.fixture(scope="module")
def config() -> ScenarioConfig:
    return load_scenario_config(ROOT / "configs" / "resource_race.toml")


@pytest.fixture(scope="module")
def headless(config: ScenarioConfig) -> EpisodeResult:
    return EpisodeRunner(config, SEED, RGG).run()


def record(config: ScenarioConfig, run_dir: Path, *, record_observations: bool) -> Path:
    recorder = RunRecorder(run_dir, record_observations=record_observations, created_at=NOW)
    EpisodeRunner(config, SEED, RGG, listeners=[recorder]).run()
    return run_dir


@pytest.fixture(scope="module")
def recorded(config: ScenarioConfig, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """시드 42 RGG 기록(관측 포함)."""
    return record(config, tmp_path_factory.mktemp("viewer") / "run", record_observations=True)


@pytest.fixture(scope="module")
def recorded_plain(config: ScenarioConfig, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """시드 42 RGG 기록(관측 없음)."""
    return record(config, tmp_path_factory.mktemp("viewer") / "plain", record_observations=False)


def live(config: ScenarioConfig, clock: FakeClock | None = None) -> ViewerController:
    source = LiveSource(config, SEED, RGG)
    return ViewerController(source) if clock is None else ViewerController(source, clock)


def step_to_end(controller: ViewerController) -> list[str]:
    """끝날 때까지 step하고, 새로 나온 프레임의 체크섬만 모은다(끝에 닿은 마지막 step은 빼고)."""
    checksums: list[str] = []
    while not controller.ended:
        before = controller.frame.tick
        controller.step()
        if controller.frame.tick != before:
            checksums.append(controller.frame.checksum)
    return checksums


def file_bytes(run_dir: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(run_dir.iterdir())}


def read_lines(run_dir: Path) -> list[dict[str, Any]]:
    text = (run_dir / "events.jsonl").read_text(encoding="ascii")
    return [json.loads(line) for line in text.splitlines()]


# ---- T-F11-01 Headless 일치 ----


def test_live_controller_matches_headless_run(
    config: ScenarioConfig, headless: EpisodeResult
) -> None:
    """T-F11-01: 시드 42 RGG를 LiveSource 컨트롤러로 끝까지 step → Tick별 체크섬 열이 같다."""
    controller = live(config)

    checksums = step_to_end(controller)

    assert headless.ticks_run == TICKS_RUN
    assert len(checksums) == TICKS_RUN
    assert checksums == list(headless.checksums)
    assert controller.frame.tick == TICKS_RUN
    assert controller.frame.done
    assert controller.frame.termination_reason == headless.termination_reason
    assert not controller.playing
    # 끝난 뒤의 step은 아무것도 바꾸지 않는다.
    controller.step()
    assert controller.frame.tick == TICKS_RUN


def test_ended_is_set_by_the_step_that_reaches_the_last_tick(config: ScenarioConfig) -> None:
    """done 프레임을 받은 그 step에서 끝난다(소스에 한 번 더 물어 None을 받기 전에)."""
    clock = FakeClock()
    controller = live(config, clock)
    for _ in range(TICKS_RUN - 1):
        controller.step()
    assert not controller.ended
    controller.play()
    clock.advance(0.2)  # 속도 5에서 정확히 한 Tick

    assert controller.update() == 1
    assert controller.frame.done and controller.ended
    assert not controller.playing
    controller.play()
    assert not controller.playing


def test_live_frames_carry_the_same_records_and_states_as_the_recorder(
    config: ScenarioConfig, recorded: Path
) -> None:
    """Live 프레임의 상태·Agent 기록이 같은 실행의 events.jsonl과 같다(`latency_ns`만 다르다)."""
    lines = read_lines(recorded)
    source = LiveSource(config, SEED, RGG)
    spec_hash = static_hash(source.current().spec)
    initial = json.loads((recorded / "initial_state.json").read_text(encoding="ascii"))
    assert source.current().checksum == initial["checksum"]

    for line in lines:
        frame = source.advance()
        assert frame is not None
        assert frame.tick == line["tick"]
        assert state_to_canonical(spec_hash, frame.state) == line["state"]
        assert frame.checksum == line["checksum"]
        assert frame.done is line["terminated"]
        assert frame.termination_reason == line["termination_reason"]
        strip = [{k: v for k, v in r.items() if k != "latency_ns"} for r in frame.records]
        assert strip == [{k: v for k, v in r.items() if k != "latency_ns"} for r in line["agents"]]
    assert source.advance() is None
    assert source.current().tick == TICKS_RUN


# ---- T-F11-02 속도 무관 ----


def test_speed_changes_do_not_change_the_frame_sequence(
    config: ScenarioConfig, headless: EpisodeResult
) -> None:
    """T-F11-02: 가짜 시계로 속도를 1 → 30 → 5로 바꾸며 진행해도 체크섬 열이 T-F11-01과 같다."""
    clock = FakeClock()
    spy = Spy(LiveSource(config, SEED, RGG))
    controller = ViewerController(spy, clock)
    controller.set_speed(1)
    controller.play()

    for _ in range(10):  # 0.5초씩 5초 → 속도 1이면 정확히 5 Tick
        clock.advance(0.5)
        controller.update()
    assert controller.frame.tick == 5

    controller.set_speed(30)
    for _ in range(4):  # 1초 → 30 Tick 안팎
        clock.advance(0.25)
        controller.update()
    assert 5 + 25 <= controller.frame.tick <= 5 + 30

    controller.set_speed(5)
    while not controller.ended:
        clock.advance(0.2)
        controller.update()

    assert [frame.checksum for frame in spy.seen] == list(headless.checksums)
    assert [frame.tick for frame in spy.seen] == list(range(1, TICKS_RUN + 1))
    assert not controller.playing


def test_update_without_play_or_time_does_nothing(config: ScenarioConfig) -> None:
    clock = FakeClock()
    controller = live(config, clock)

    clock.advance(10)
    assert controller.update() == 0
    controller.play()
    assert controller.update() == 0  # play 뒤 시간이 흐르지 않았다
    clock.advance(0.1)  # 속도 5에서 한 Tick(0.2초)이 안 된다
    assert controller.update() == 0
    clock.advance(0.1)
    assert controller.update() == 1
    assert controller.frame.tick == 1


def test_paused_time_is_not_caught_up_later(config: ScenarioConfig) -> None:
    """멈춰 있던 동안의 시간은 재생을 다시 시작해도 따라잡지 않는다."""
    clock = FakeClock()
    controller = live(config, clock)
    controller.play()
    clock.advance(0.2)
    controller.update()
    controller.pause()
    clock.advance(60)
    controller.update()
    controller.play()
    clock.advance(0.2)

    assert controller.update() == 1
    assert controller.frame.tick == 2


def test_long_stall_catches_up_at_most_one_second(config: ScenarioConfig) -> None:
    """루프가 오래 멈췄다 돌아와도 한 번에 1초 분량(speed개)까지만 진행하고 나머지는 버린다."""
    clock = FakeClock()
    controller = live(config, clock)
    controller.play()

    clock.advance(100)
    assert controller.update() == 5
    clock.advance(0.1)
    assert controller.update() == 0  # 버린 시간이 남아 있지 않다
    clock.advance(2.9)  # 3초 → 15 Tick 분량도 5 Tick까지만
    assert controller.update() == 5
    assert controller.frame.tick == 10


def test_speed_change_drops_time_accumulated_at_the_old_speed(config: ScenarioConfig) -> None:
    """속도 1에서 0.9초 쌓인 뒤 30으로 바꾸면, 쌓인 시간이 새 속도로 27 Tick이 되지 않는다."""
    clock = FakeClock()
    controller = live(config, clock)
    controller.set_speed(1)
    controller.play()
    clock.advance(0.9)
    assert controller.update() == 0

    controller.set_speed(30)

    assert controller.update() == 0
    clock.advance(0.1)
    assert controller.update() == 3


def test_speed_controls(config: ScenarioConfig) -> None:
    controller = live(config)
    assert controller.speed == 5
    assert SPEEDS == (1, 2, 5, 10, 30)

    controller.faster()
    assert controller.speed == 10
    for _ in range(5):
        controller.faster()
    assert controller.speed == 30
    for _ in range(10):
        controller.slower()
    assert controller.speed == 1
    with pytest.raises(ValueError, match="속도"):
        controller.set_speed(3)
    with pytest.raises(ValueError, match="speed"):
        ViewerController(LiveSource(config, SEED, RGG), speed=4)


# ---- T-F11-03 Reset ----


def test_reset_returns_to_tick_zero_and_replays_the_same_ticks(config: ScenarioConfig) -> None:
    """T-F11-03: 20 Tick 진행 후 reset → tick 0. 다시 진행한 1~20 Tick 체크섬이 처음과 같다."""
    controller = live(config)
    initial = controller.frame
    first = [controller.frame.checksum]
    for _ in range(20):
        controller.step()
        first.append(controller.frame.checksum)
    old_runner = controller.source.runner if isinstance(controller.source, LiveSource) else None
    controller.select_agent("agent_02")
    controller.toggle_view()
    controller.play()

    controller.reset()

    assert controller.frame.tick == 0
    assert controller.frame.checksum == initial.checksum
    assert controller.frame.state == initial.state
    assert not controller.playing and not controller.ended
    assert list(controller.log) == [] and controller.last_records == {}
    # 선택 Agent와 관측 모드는 그대로다.
    assert controller.selected == "agent_02" and controller.observation_view
    assert isinstance(controller.source, LiveSource)
    assert controller.source.runner is not old_runner
    again = [controller.frame.checksum]
    for _ in range(20):
        controller.step()
        again.append(controller.frame.checksum)
    assert again == first


def test_live_reset_after_episode_end_runs_again(
    config: ScenarioConfig, headless: EpisodeResult
) -> None:
    controller = live(config)
    step_to_end(controller)
    controller.play()
    assert not controller.playing  # 끝에서는 재생하지 않는다

    controller.reset()

    assert step_to_end(controller) == list(headless.checksums)


def test_live_reset_ignores_later_changes_to_the_arguments(config: ScenarioConfig) -> None:
    lineup = list(RGG)
    params: dict[str, dict[str, object]] = {"greedy": {}}
    controller = ViewerController(LiveSource(config, SEED, lineup, policy_params=params))
    first = [controller.frame.checksum]
    for _ in range(30):
        controller.step()
        first.append(controller.frame.checksum)

    lineup[:] = ["random", "random", "random"]
    params["random"] = {}
    controller.reset()

    again = [controller.frame.checksum]
    for _ in range(30):
        controller.step()
        again.append(controller.frame.checksum)
    assert again == first


def test_live_source_rejects_bad_setup(config: ScenarioConfig) -> None:
    with pytest.raises(ValueError, match="scenario.agents"):
        LiveSource(config, SEED, ("random",))
    with pytest.raises(ValueError):
        LiveSource(config, -1, RGG)


# ---- T-F11-04 Replay 무변경 ----


def test_replay_controls_do_not_touch_the_record(recorded: Path, tmp_path: Path) -> None:
    """T-F11-04: ReplaySource로 재생·정지·리셋을 해도 파일 바이트가 그대로이고 상태 열이 events의
    `state` 열과 같다."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    before = file_bytes(run_dir)
    lines = read_lines(run_dir)
    clock = FakeClock()
    spy = Spy(ReplaySource(load_run(run_dir)))
    controller = ViewerController(spy, clock)
    spec_hash = static_hash(controller.frame.spec)

    controller.play()
    for _ in range(10):
        clock.advance(0.2)
        controller.update()
    controller.pause()
    clock.advance(5)
    controller.update()
    controller.step()
    controller.reset()
    assert controller.frame.tick == 0
    spy.seen.clear()
    controller.set_speed(30)
    controller.play()
    while not controller.ended:
        clock.advance(1 / 3)
        controller.update()

    assert file_bytes(run_dir) == before
    assert [state_to_canonical(spec_hash, f.state) for f in spy.seen] == [
        line["state"] for line in lines
    ]
    assert [f.checksum for f in spy.seen] == [line["checksum"] for line in lines]
    assert controller.frame.done and controller.frame.termination_reason == "ALL_INACTIVE"
    controller.reset()
    assert file_bytes(run_dir) == before


def test_replay_does_not_reopen_files_after_loading(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ReplaySource는 만들 때 받은 RecordedRun만 쓴다. 재생 중 파일을 열면 예외가 나게 바꾼다."""
    source = ReplaySource(load_run(recorded))

    def no_io(*args: object, **kwargs: object) -> None:
        raise AssertionError("재생 중 파일을 열었다")

    monkeypatch.setattr("builtins.open", no_io)
    monkeypatch.setattr(Path, "open", no_io)
    monkeypatch.setattr(Path, "read_bytes", no_io)
    monkeypatch.setattr(Path, "read_text", no_io)
    controller = ViewerController(source)
    step_to_end(controller)
    controller.reset()
    step_to_end(controller)

    assert controller.frame.tick == TICKS_RUN


def test_replay_never_calls_the_engine_or_policies(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("Replay가 엔진·Runner를 불렀다")

    monkeypatch.setattr(engine_module, "step", forbidden)
    monkeypatch.setattr(controller_module, "EpisodeRunner", forbidden)
    controller = ViewerController(ReplaySource(load_run(recorded)))

    step_to_end(controller)
    controller.reset()

    assert controller.frame.tick == 0


def test_replay_frames_match_iter_frames_and_initial_state(recorded: Path) -> None:
    run = load_run(recorded)
    source = ReplaySource(run)
    frames = source.frames

    assert [f.tick for f in frames] == list(range(TICKS_RUN + 1))
    assert frames[0].state == run.initial_state
    assert frames[0].records == ()
    assert frames[0].checksum == run.initial["checksum"]
    assert frames[0].checksum == state_checksum(static_hash(run.spec), run.initial_state)
    assert [f.state for f in frames[1:]] == list(run.states)
    assert [list(f.records) for f in frames[1:]] == [t["agents"] for t in run.ticks]
    assert not any(f.done for f in frames[:-1]) and frames[-1].done
    assert source.info == SourceInfo(
        mode="replay",
        name="run",
        seed=SEED,
        policies={"agent_01": "random", "agent_02": "greedy", "agent_03": "greedy"},
    )


def test_replay_of_partial_record_ends_without_done(recorded: Path, tmp_path: Path) -> None:
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    events = run_dir / "events.jsonl"
    data = events.read_bytes()
    events.write_bytes(data[: data.rfind(b"\n", 0, len(data) - 1) + 20])  # 마지막 줄을 자른다
    controller = ViewerController(ReplaySource(load_run(run_dir, allow_partial=True)))

    controller.play()
    ticks = step_to_end(controller)

    assert len(ticks) == TICKS_RUN - 1
    assert controller.ended and not controller.frame.done
    assert controller.frame.tick == TICKS_RUN - 1


def test_replay_info_tolerates_odd_manifest(recorded: Path, tmp_path: Path) -> None:
    """정보 표시용 manifest 값(seed, run_id)은 형식이 틀려도 재생한다. 정책 배치는 `load_run()`이
    검사한 manifest `lineup`(`RecordedRun.policies`)을 쓴다. lineup 형식 오류는 읽기 오류다(#43,
    F10 테스트)."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "odd"))
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="ascii"))
    manifest["seed"] = True
    manifest["run_id"] = 7
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="ascii")

    info = ReplaySource(load_run(run_dir)).info

    assert info.seed is None
    assert dict(info.policies) == {"agent_01": "random", "agent_02": "greedy", "agent_03": "greedy"}
    assert info.name == "odd"  # run_id가 문자열이 아니면 디렉터리 이름


def test_replay_name_uses_run_id_even_for_dot_path(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`replay . --view`처럼 `Path(".")`로 읽어도 이름이 비지 않는다."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "somewhere"))
    monkeypatch.chdir(run_dir)

    assert ReplaySource(load_run(Path("."))).info.name == "run"  # 기록할 때의 run_id
    manifest = json.loads(Path("manifest.json").read_text(encoding="ascii"))
    del manifest["run_id"]
    Path("manifest.json").write_text(json.dumps(manifest), encoding="ascii")
    assert ReplaySource(load_run(Path("."))).info.name == "somewhere"


# ---- 관측(Vision) ----


def last_decision_tick(frames: tuple[ViewFrame, ...], agent_id: str, upto: int) -> int:
    ticks = [
        f.tick for f in frames[1 : upto + 1] if any(r["agent_id"] == agent_id for r in f.records)
    ]
    return ticks[-1]


def test_live_visions_are_the_observations_of_that_tick(config: ScenarioConfig) -> None:
    """프레임 k의 관측은 Tick k에 결정하며 받은 관측(프레임 k-1 상태로 만든 것)이고, 프레임 0은
    Tick 1의 관측이다. 비활성 Agent는 마지막 관측을 유지한다."""
    source = LiveSource(config, SEED, RGG)
    runner = source.runner
    frames = [source.current()]
    while (frame := source.advance()) is not None:
        frames.append(frame)

    first = build_all(frames[0].spec, frames[0].state, runner.public_rules)
    assert frames[0].visions == {a: vision_from_observation(o) for a, o in first.items()}
    for before, frame in zip(frames, frames[1:], strict=False):
        for agent_id in before.state.active_ids():
            expected = build_observation(frame.spec, before.state, agent_id, runner.public_rules)
            assert frame.visions[agent_id] == vision_from_observation(expected)
            assert frame.visions[agent_id].tick == frame.tick
    # agent_02는 Tick 100에 EXHAUSTED가 됐다(F10 PROGRESS의 같은 실행).
    final = frames[-1]
    assert final.state.agent("agent_02").status is AgentStatus.EXHAUSTED
    last = last_decision_tick(tuple(frames), "agent_02", TICKS_RUN)
    assert final.visions["agent_02"] == frames[last].visions["agent_02"]
    assert final.visions["agent_02"].tick == last < TICKS_RUN


@pytest.mark.parametrize("observations", [True, False], ids=["recorded", "recomputed"])
def test_replay_visions_match_observation_at(
    recorded: Path, recorded_plain: Path, observations: bool
) -> None:
    run = load_run(recorded if observations else recorded_plain)
    frames = ReplaySource(run).frames

    assert frames[0].visions == frames[1].visions
    for frame in frames[1:]:
        before = run.initial_state if frame.tick == 1 else run.states[frame.tick - 2]
        for agent_id in run.spec.agent_ids:
            vision = frame.visions[agent_id]
            if agent_id in before.active_ids():
                expected = vision_from_observation(
                    observation_at(run, frame.tick, agent_id), recorded=observations
                )
                assert vision == expected
            else:
                last = last_decision_tick(frames, agent_id, frame.tick)
                assert vision == frames[last].visions[agent_id]


def assert_next_visions_follow_the_state(frames: tuple[ViewFrame, ...] | list[ViewFrame]) -> int:
    """모든 프레임의 `next_visions`가 그 상태의 ACTIVE Agent만 담고, 시야 중심이 그 상태의 Agent
    위치와 같은지 본다. 같은 프레임의 `visions` 중심이 어긋난 Agent 수를 돌려준다."""
    moved = 0
    for frame in frames:
        assert set(frame.next_visions) == set(frame.state.active_ids())
        for agent_id, upcoming in frame.next_visions.items():
            assert upcoming.position == frame.state.agent(agent_id).position
            assert upcoming.tick == frame.tick + 1
            vision = frame.visions.get(agent_id)
            moved += vision is not None and vision.position != upcoming.position
    return moved


def test_live_next_visions_are_built_from_the_frame_state(config: ScenarioConfig) -> None:
    """전체 보기의 시야(`next_visions`)는 프레임 상태로 만든 다음 Tick 관측이라 중심이 그려진
    Agent 위치와 같다. 다음 프레임의 관측(Runner가 같은 상태로 만든 것)과도 같다."""
    source = LiveSource(config, SEED, RGG)
    runner = source.runner
    frames = [source.current()]
    while (frame := source.advance()) is not None:
        frames.append(frame)

    assert frames[0].next_visions == frames[0].visions
    for frame in frames:
        expected = build_all(frame.spec, frame.state, runner.public_rules)
        assert frame.next_visions == {a: vision_from_observation(o) for a, o in expected.items()}
    for frame, after in zip(frames, frames[1:], strict=False):
        assert frame.next_visions == {a: after.visions[a] for a in frame.state.active_ids()}
    # 결정 관측(`visions`)으로 그리면 이동한 Agent와 마름모 중심이 어긋났다(PR #42 리뷰).
    assert assert_next_visions_follow_the_state(frames) > 0
    assert frames[-1].next_visions == {}  # ALL_INACTIVE로 끝났다


@pytest.mark.parametrize("observations", [True, False], ids=["recorded", "recomputed"])
def test_replay_next_visions_are_the_next_tick_observations(
    recorded: Path, recorded_plain: Path, observations: bool
) -> None:
    run = load_run(recorded if observations else recorded_plain)
    frames = ReplaySource(run).frames

    for frame, after in zip(frames, frames[1:], strict=False):
        assert frame.next_visions == {a: after.visions[a] for a in frame.state.active_ids()}
        assert all(v.recorded is observations for v in frame.next_visions.values())
    assert assert_next_visions_follow_the_state(frames) > 0
    assert frames[-1].next_visions == {}


def test_partial_record_rebuilds_the_last_next_visions(recorded: Path, tmp_path: Path) -> None:
    """중단된 기록의 마지막 프레임에는 다음 Tick 기록이 없어 그 상태로 다시 계산한다."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    events = run_dir / "events.jsonl"
    events.write_bytes(events.read_bytes()[:-10])
    run = load_run(run_dir, allow_partial=True)

    frames = ReplaySource(run).frames

    last = frames[-1]
    assert last.tick == len(run.ticks) < TICKS_RUN and last.state.active_ids()
    assert last.next_visions == {
        agent_id: vision_from_observation(
            build_observation(run.spec, last.state, agent_id, run.public_rules)
        )
        for agent_id in last.state.active_ids()
    }
    assert not any(v.recorded for v in last.next_visions.values())
    assert_next_visions_follow_the_state(frames)


def test_malformed_recorded_observation_falls_back_to_recomputation(
    recorded: Path, tmp_path: Path
) -> None:
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    lines = read_lines(run_dir)
    lines[9]["observations"]["agent_01"]["visible_tiles"] = "broken"  # Tick 10
    del lines[9]["observations"]["agent_02"]
    # 격자 밖 좌표(Pygame Rect가 받지 못하는 큰 정수 포함)와 다른 Tick의 관측
    lines[10]["observations"]["agent_01"]["visible_tiles"][0]["position"] = [10**20, 0]  # Tick 11
    lines[10]["observations"]["agent_02"]["visible_agents"] = [
        {"agent_id": "agent_09", "position": [20, 3]}
    ]
    lines[10]["observations"]["agent_03"]["tick"] = 12
    (run_dir / "events.jsonl").write_text(
        "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines), encoding="ascii"
    )
    run = load_run(run_dir)

    frames = ReplaySource(run).frames

    for agent_id in ("agent_01", "agent_02"):
        assert frames[10].visions[agent_id] == vision_from_observation(
            observation_at(run, 10, agent_id)
        )
        assert not frames[10].visions[agent_id].recorded
    assert frames[10].visions["agent_03"].recorded
    for agent_id in ("agent_01", "agent_02", "agent_03"):
        assert frames[11].visions[agent_id] == vision_from_observation(
            observation_at(run, 11, agent_id)
        )
    assert frames[12].visions["agent_01"].recorded


def test_recorded_observation_with_a_wrong_position_is_recomputed(
    recorded: Path, tmp_path: Path
) -> None:
    """자기 위치가 Tick 시작 상태와 다른 기록(격자 안이라 형식은 맞다)은 다시 계산한다. 그래야
    전체 보기의 시야 중심이 그려진 Agent 위치와 맞는다."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    lines = read_lines(run_dir)
    me = lines[10]["observations"]["agent_01"]["self_state"]  # Tick 11
    x, y = me["position"]
    me["position"] = [x + 1 if x == 0 else x - 1, y]
    (run_dir / "events.jsonl").write_text(
        "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines), encoding="ascii"
    )
    run = load_run(run_dir)

    frames = ReplaySource(run).frames

    expected = vision_from_observation(observation_at(run, 11, "agent_01"))
    assert frames[11].visions["agent_01"] == expected
    assert frames[10].next_visions["agent_01"] == expected
    assert frames[11].visions["agent_02"].recorded
    assert_next_visions_follow_the_state(frames)


def test_recorded_observation_of_an_inactive_agent_is_ignored(
    recorded: Path, tmp_path: Path
) -> None:
    """Tick을 ACTIVE로 시작하지 않은 Agent의 관측이 기록에 끼어 있어도 쓰지 않는다."""
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    lines = read_lines(run_dir)
    last = max(i for i, line in enumerate(lines) if "agent_02" in line["observations"])
    later = last + 5  # agent_02가 이미 비활성인 Tick
    forged = json.loads(json.dumps(lines[last]["observations"]["agent_02"]))
    forged["tick"] = later + 1
    lines[later]["observations"]["agent_02"] = forged
    (run_dir / "events.jsonl").write_text(
        "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines), encoding="ascii"
    )

    frames = ReplaySource(load_run(run_dir)).frames

    assert frames[later + 1].visions["agent_02"] == frames[last + 1].visions["agent_02"]
    assert frames[later + 1].visions["agent_02"].tick == last + 1


def test_unrecomputable_observation_is_left_out(
    recorded_plain: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """규칙이 바뀐 옛 기록처럼 관측을 다시 만들 수 없으면 그 Agent의 관측을 비운다."""

    def broken(*args: object) -> None:
        raise ValueError("public_rules가 spec과 다르다")

    monkeypatch.setattr(controller_module, "observation_at", broken)
    controller = ViewerController(ReplaySource(load_run(recorded_plain)))

    controller.step()

    assert controller.frame.visions == {}
    assert controller.vision() is None
    assert controller.frame.next_visions == {}
    assert controller.next_vision() is None


def test_replay_of_record_without_ticks_still_has_frame_zero_visions(
    recorded: Path, tmp_path: Path
) -> None:
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    events = run_dir / "events.jsonl"
    events.write_bytes(events.read_bytes()[:50])  # 첫 줄도 잘렸다
    run = load_run(run_dir, allow_partial=True)
    assert run.ticks == ()

    controller = ViewerController(ReplaySource(run))

    assert controller.frame.tick == 0
    expected = build_observation(run.spec, run.initial_state, "agent_01", run.public_rules)
    assert controller.vision() == vision_from_observation(expected)
    assert controller.next_vision() == controller.vision()
    controller.step()
    assert controller.ended and controller.frame.tick == 0


def observation_doc() -> dict[str, Any]:
    return {
        "tick": 3,
        "self_state": {"agent_id": "agent_01", "position": [1, 2], "energy": 9, "inventory": 1},
        "visible_tiles": [
            {"position": [1, 2], "tile": "EMPTY"},
            {"position": [1, 1], "tile": "WALL"},
        ],
        "visible_resources": [{"position": [1, 2], "type": "LOOT", "amount": 2}],
        "visible_agents": [{"agent_id": "agent_02", "position": [1, 1]}],
        "legal_actions": [],
        "public_rules": {},
    }


GRID = GridMap(3, 3, ((TileType.EMPTY,) * 3,) * 3)


def test_vision_from_dict_reads_recorded_observation() -> None:
    vision = vision_from_dict("agent_01", observation_doc(), grid=GRID, tick=3)

    assert vision == Vision(
        agent_id="agent_01",
        tick=3,
        position=Position(1, 2),
        energy=9,
        inventory=1,
        cells=frozenset({Position(1, 2), Position(1, 1)}),
        resources={Position(1, 2): Resource(ResourceType.LOOT, 2)},
        agents={"agent_02": Position(1, 1)},
        recorded=True,
    )


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("tick",), True),
        (("tick",), "3"),
        (("self_state", "agent_id"), "agent_09"),
        (("self_state", "position"), [1]),
        (("self_state", "position"), [1, False]),
        (("self_state", "energy"), 1.5),
        (("visible_tiles",), {}),
        (("visible_tiles", 0), [1, 2]),
        (("visible_resources", 0, "type"), "GOLD"),
        (("visible_resources", 0, "type"), ["LOOT"]),
        (("visible_resources", 0, "amount"), None),
        (("visible_agents", 0, "agent_id"), 2),
        (("visible_agents", 0, "position"), "1,1"),
        (("self_state", "position"), [3, 0]),
        (("self_state", "position"), [0, -1]),
        (("visible_tiles", 0, "position"), [10**20, 0]),
        (("visible_resources", 0, "position"), [0, 3]),
        (("visible_agents", 0, "position"), [-1, 1]),
        (("tick",), 4),
    ],
)
def test_vision_from_dict_rejects_malformed_values(
    path: tuple[str | int, ...], value: object
) -> None:
    doc = observation_doc()
    target: Any = doc
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value

    with pytest.raises(ValueError):
        vision_from_dict("agent_01", doc, grid=GRID, tick=3)


@pytest.mark.parametrize("key", ["tick", "self_state", "visible_tiles", "visible_resources"])
def test_vision_from_dict_rejects_missing_keys(key: str) -> None:
    doc = observation_doc()
    del doc[key]

    with pytest.raises(ValueError, match=key):
        vision_from_dict("agent_01", doc, grid=GRID, tick=3)
    with pytest.raises(ValueError):
        vision_from_dict("agent_01", ["not", "a", "dict"], grid=GRID, tick=3)


# ---- 선택·보기·이벤트 ----


def test_selection_and_view_toggle(config: ScenarioConfig) -> None:
    controller = live(config)
    assert controller.agent_ids == ("agent_01", "agent_02", "agent_03")
    assert controller.selected == "agent_01" and not controller.observation_view

    controller.select_agent("agent_03")
    assert controller.selected == "agent_03"
    controller.select_next()
    assert controller.selected == "agent_01"
    assert controller.select_index(1) and controller.selected == "agent_02"
    assert not controller.select_index(3) and controller.selected == "agent_02"
    assert not controller.select_index(-1)
    with pytest.raises(KeyError):
        controller.select_agent("agent_04")
    controller.toggle_view()
    assert controller.observation_view
    assert controller.vision() == controller.frame.visions["agent_02"]
    assert controller.next_vision() == controller.frame.next_visions["agent_02"]
    controller.toggle_view()
    assert not controller.observation_view


def test_step_pauses_and_records_last_actions_and_log(config: ScenarioConfig) -> None:
    clock = FakeClock()
    controller = live(config, clock)
    controller.play()

    controller.step()

    assert not controller.playing
    assert controller.frame.tick == 1
    assert set(controller.last_records) == {"agent_01", "agent_02", "agent_03"}
    tick, record = controller.last_records["agent_02"]
    assert tick == 1 and record["agent_id"] == "agent_02"
    step_to_end(controller)
    # 비활성이 된 Agent의 마지막 기록은 그 Agent가 마지막으로 결정한 Tick이다.
    tick, record = controller.last_records["agent_02"]
    assert tick < TICKS_RUN and record["status_after"] == "EXHAUSTED"
    log = list(controller.log)
    assert log[-1] == f"t{TICKS_RUN} episode end: ALL_INACTIVE"
    assert f"t{tick} agent_02 -> EXHAUSTED" in log


@pytest.fixture(scope="module")
def base_frame(config: ScenarioConfig) -> ViewFrame:
    return LiveSource(config, SEED, RGG).current()


def make_frame(
    base: ViewFrame, records: tuple[dict[str, object], ...], *, done: bool = False
) -> ViewFrame:
    return replace(
        base,
        tick=7,
        records=records,
        done=done,
        termination_reason="MAX_TICKS" if done else None,
    )


def test_describe_events_lists_notable_things_only(base_frame: ViewFrame) -> None:
    move = {"type": "MOVE", "direction": "E"}
    records: tuple[dict[str, object], ...] = (
        {
            "agent_id": "a1",
            "submitted_action": move,
            "outcome": "SUCCESS",
            "collected": None,
            "status_after": "ACTIVE",
            "fallback": None,
        },
        {
            "agent_id": "a2",
            "submitted_action": move,
            "outcome": "BLOCKED_WALL",
            "collected": None,
            "status_after": "ACTIVE",
            "fallback": None,
        },
        {
            "agent_id": "a3",
            "submitted_action": {"type": "COLLECT"},
            "outcome": "SUCCESS",
            "collected": "LOOT",
            "status_after": "ACTIVE",
            "fallback": None,
        },
        {
            "agent_id": "a4",
            "submitted_action": {"type": "WAIT"},
            "outcome": "SUCCESS",
            "collected": None,
            "status_after": "EXHAUSTED",
            "fallback": {"reason": "POLICY_ERROR", "detail": "x"},
        },
        {
            "agent_id": "a5",
            "submitted_action": {"type": "EXTRACT"},
            "outcome": "SUCCESS",
            "collected": None,
            "status_after": "EXTRACTED",
            "fallback": None,
        },
    )

    assert describe_events(make_frame(base_frame, records, done=True)) == [
        "t7 a2 MOVE E failed: BLOCKED_WALL",
        "t7 a3 collected LOOT",
        "t7 a4 fallback POLICY_ERROR",
        "t7 a4 -> EXHAUSTED",
        "t7 a5 -> EXTRACTED",
        "t7 episode end: MAX_TICKS",
    ]
    assert describe_events(make_frame(base_frame, ())) == []


def test_describe_events_tolerates_malformed_records(base_frame: ViewFrame) -> None:
    lines = describe_events(
        make_frame(base_frame, ({"agent_id": 5, "outcome": None, "fallback": "x"},))
    )

    assert lines == ["t7 5 - failed: None", "t7 5 -> None"]
    long = describe_events(
        make_frame(
            base_frame,
            (
                {
                    "agent_id": "a" * 100,
                    "outcome": "SUCCESS",
                    "status_after": "ACTIVE",
                    "collected": None,
                },
            ),
        )
    )
    assert long == []


def test_action_text() -> None:
    assert action_text({"type": "MOVE", "direction": "N"}) == "MOVE N"
    assert action_text({"type": "WAIT"}) == "WAIT"
    assert action_text(None) == "-"
    assert action_text([1, 2]) == "[1, 2]"
