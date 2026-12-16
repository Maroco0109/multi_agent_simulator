"""F11 Pygame 렌더러 인수 테스트 T-F11-05, 의존성 없음 T-F11-06, CLI `run --view`·`replay --view`.

창은 `SDL_VIDEODRIVER=dummy`로 띄우지 않는다. CLI 테스트는 이벤트 루프(`PygameViewer.run`)를
끝까지 step하는 함수로 바꿔 끼운다.
"""

import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pygame
import pytest

import mas_sandbox.viewer.pygame_viewer as viewer_module
from mas_sandbox.cli import main
from mas_sandbox.core.models import Position
from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.telemetry import RunRecorder
from mas_sandbox.telemetry.replay import load_run
from mas_sandbox.viewer.controller import LiveSource, ReplaySource, ViewerController
from mas_sandbox.viewer.pygame_viewer import (
    LOOT,
    SUPPLY,
    PygameViewer,
    ascii_text,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"
NOW = datetime(2026, 12, 16, 9, 0, 0, tzinfo=UTC)
SEED = 42
RGG = ("random", "greedy", "greedy")
RUN_ARGS = ["run", "--config", str(CONFIG), "--seed", "42", "--policies", "random,greedy,greedy"]

KEYS = [
    (pygame.K_SPACE, " "),
    (pygame.K_v, "v"),
    (pygame.K_TAB, "\t"),
    (pygame.K_EQUALS, "+"),
    (pygame.K_2, "2"),
    (pygame.K_MINUS, "-"),
    (pygame.K_SPACE, " "),
    (pygame.K_3, "3"),
    (pygame.K_v, "v"),
    (pygame.K_RIGHT, ""),
]
"""렌더 smoke에서 프레임마다 하나씩 넣는 키(Esc·R 제외)."""


@pytest.fixture(autouse=True)
def dummy_display(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    yield
    pygame.display.quit()


@pytest.fixture(scope="module")
def config() -> ScenarioConfig:
    return load_scenario_config(CONFIG)


def record(config: ScenarioConfig, run_dir: Path, *, record_observations: bool) -> Path:
    recorder = RunRecorder(run_dir, record_observations=record_observations, created_at=NOW)
    EpisodeRunner(config, SEED, RGG, listeners=[recorder]).run()
    return run_dir


@pytest.fixture(scope="module")
def recorded(config: ScenarioConfig, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return record(config, tmp_path_factory.mktemp("render") / "run", record_observations=True)


@pytest.fixture(scope="module")
def recorded_plain(config: ScenarioConfig, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return record(config, tmp_path_factory.mktemp("render") / "plain", record_observations=False)


def post_key(key: int, unicode: str = "") -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=0))


def render_frames(controller: ViewerController, count: int) -> None:
    with PygameViewer(controller) as viewer:
        for i in range(count):
            key, unicode = KEYS[i % len(KEYS)]
            post_key(key, unicode)
            controller.step()
            assert viewer.frame_once()


# ---- T-F11-05 렌더 smoke ----


def test_live_renders_thirty_frames(config: ScenarioConfig) -> None:
    """T-F11-05: dummy 드라이버에서 Live 30프레임을 키 입력과 함께 그린다. 예외 없음."""
    controller = ViewerController(LiveSource(config, SEED, RGG))

    render_frames(controller, 30)

    assert controller.frame.tick >= 30


@pytest.mark.parametrize("observations", [True, False], ids=["recorded", "plain"])
def test_replay_renders_thirty_frames(
    recorded: Path, recorded_plain: Path, observations: bool
) -> None:
    """T-F11-05: Replay 30프레임(관측 기록 있음·없음)."""
    controller = ViewerController(
        ReplaySource(load_run(recorded if observations else recorded_plain))
    )

    render_frames(controller, 30)

    assert controller.frame.tick >= 30


def test_replay_renders_to_the_end_and_after_reset(recorded: Path) -> None:
    controller = ViewerController(ReplaySource(load_run(recorded)))
    with PygameViewer(controller) as viewer:
        controller.toggle_view()
        while not controller.ended:
            controller.step()
            viewer.draw()
        assert viewer._status() == "ENDED: ALL_INACTIVE"
        for agent_id in controller.agent_ids:  # 비활성 Agent는 마지막 관측으로 그린다
            controller.select_agent(agent_id)
            viewer.draw()
        post_key(pygame.K_r, "r")
        assert viewer.frame_once()
        assert controller.frame.tick == 0


def test_partial_record_status_and_missing_vision(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    events = run_dir / "events.jsonl"
    events.write_bytes(events.read_bytes()[:-10])
    controller = ViewerController(ReplaySource(load_run(run_dir, allow_partial=True)))
    controller.toggle_view()
    monkeypatch.setattr(controller, "vision", lambda: None)

    with PygameViewer(controller) as viewer:
        while not controller.ended:
            controller.step()
        viewer.draw()

        assert viewer._status() == "END OF RECORD (episode not finished)"
        assert viewer._view_text() == "View WORLD (no observation)"


def test_observation_view_hides_what_the_agent_does_not_see(config: ScenarioConfig) -> None:
    """관측 모드는 시야 밖 칸을 어둡게 하고 시야 밖 자원을 그리지 않는다."""
    controller = ViewerController(LiveSource(config, SEED, RGG))
    vision = controller.vision()
    assert vision is not None
    state = controller.frame.state
    hidden = [p for p in state.resources if p not in vision.cells]
    seen = [p for p in state.resources if p in vision.cells]
    assert hidden and seen

    def pixel(viewer: PygameViewer, p: Position) -> tuple[int, int, int]:
        color = viewer.screen.get_at(viewer._rect(p).center)
        return (color.r, color.g, color.b)

    with PygameViewer(controller) as viewer:
        viewer.draw()
        world = {p: pixel(viewer, p) for p in hidden}
        world_seen = {p: pixel(viewer, p) for p in seen}
        assert all(color in (SUPPLY, LOOT) for color in world.values())
        empty = Position(19, 19)
        world_empty = pixel(viewer, empty)

        controller.toggle_view()
        viewer.draw()
        observed = {p: pixel(viewer, p) for p in hidden}
        assert not any(color in (SUPPLY, LOOT) for color in observed.values())
        assert sum(pixel(viewer, empty)) < sum(world_empty)
        # 시야 안 칸은 두 모드에서 똑같이 그린다(전체 보기에도 시야 칠이 얹힌다).
        assert {p: pixel(viewer, p) for p in seen} == world_seen


def test_keys_map_to_controller_commands(config: ScenarioConfig) -> None:
    controller = ViewerController(LiveSource(config, SEED, RGG))
    with PygameViewer(controller) as viewer:
        assert viewer.handle_key(pygame.K_SPACE, " ") and controller.playing
        assert viewer.handle_key(pygame.K_SPACE, " ") and not controller.playing
        viewer.handle_key(pygame.K_RIGHT)
        assert controller.frame.tick == 1
        viewer.handle_key(pygame.K_EQUALS, "+")
        assert controller.speed == 10
        viewer.handle_key(pygame.K_KP_PLUS)
        assert controller.speed == 30
        viewer.handle_key(pygame.K_MINUS, "-")
        viewer.handle_key(pygame.K_KP_MINUS)
        assert controller.speed == 5
        viewer.handle_key(pygame.K_SEMICOLON, "+")  # 다른 배열의 + 키도 unicode로 받는다
        assert controller.speed == 10
        viewer.handle_key(pygame.K_3, "3")
        assert controller.selected == "agent_03"
        viewer.handle_key(pygame.K_KP1)
        assert controller.selected == "agent_01"
        viewer.handle_key(pygame.K_9, "9")  # 없는 Agent 번호는 무시
        assert controller.selected == "agent_01"
        viewer.handle_key(pygame.K_TAB, "\t")
        assert controller.selected == "agent_02"
        viewer.handle_key(pygame.K_v, "v")
        assert controller.observation_view
        viewer.handle_key(pygame.K_r, "r")
        assert controller.frame.tick == 0
        assert viewer.handle_key(pygame.K_a, "a")  # 모르는 키는 무시
        assert not viewer.handle_key(pygame.K_ESCAPE)


@pytest.mark.parametrize("event", ["quit", "escape"])
def test_frame_once_reports_close_request(config: ScenarioConfig, event: str) -> None:
    controller = ViewerController(LiveSource(config, SEED, RGG))
    with PygameViewer(controller) as viewer:
        assert viewer.frame_once()
        if event == "quit":
            pygame.event.post(pygame.event.Event(pygame.QUIT))
        else:
            post_key(pygame.K_ESCAPE)
        assert not viewer.frame_once()


def test_run_loop_stops_when_closed(
    config: ScenarioConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller = ViewerController(LiveSource(config, SEED, RGG))
    calls: list[int] = []

    def fake_frame_once(self: PygameViewer) -> bool:
        calls.append(1)
        return len(calls) < 3

    monkeypatch.setattr(PygameViewer, "frame_once", fake_frame_once)
    viewer_module.run_viewer(controller)

    assert len(calls) == 3
    assert not pygame.display.get_init()  # 끝나면 창을 닫는다


def test_long_and_non_ascii_text_is_drawn(config: ScenarioConfig) -> None:
    controller = ViewerController(LiveSource(config, SEED, RGG))
    controller.last_records["agent_01"] = (
        3,
        {
            "submitted_action": {"type": "MOVE", "direction": "E"},
            "applied_action": {"type": "WAIT"},
            "outcome": "BLOCKED_WALL",
            "fallback": {"reason": "POLICY_ERROR", "detail": "x"},
            "reason_summary": "정책 이유 " + "x" * 300,
        },
    )
    with PygameViewer(controller) as viewer:
        viewer.draw()

    assert ascii_text("정책 x") == "\\uc815\\ucc45 x"


# ---- CLI `--view` ----


def step_through(self: PygameViewer, fps: int = 60) -> None:
    """이벤트 루프 대신 끝까지 한 Tick씩 진행하며 그린다."""
    while not self.controller.ended:
        self.controller.step()
        assert self.frame_once()


def test_run_view_prints_the_same_summary_as_headless(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*RUN_ARGS, "--no-record"]) == 0
    headless = capsys.readouterr().out
    monkeypatch.setattr(PygameViewer, "run", step_through)

    assert main([*RUN_ARGS, "--view", "--no-record"]) == 0

    out = capsys.readouterr()
    assert out.out == headless
    assert "최종 체크섬" in out.out
    assert out.err == ""


def test_run_view_does_not_record_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def close_early(self: PygameViewer, fps: int = 60) -> None:
        for _ in range(3):
            self.controller.step()
        self.frame_once()

    monkeypatch.setattr(PygameViewer, "run", close_early)

    assert main([*RUN_ARGS, "--view", "--out", str(tmp_path / "runs")]) == 0

    out = capsys.readouterr()
    assert "Viewer 종료 · tick 3/200에서 닫았다 (에피소드가 끝나지 않았다)" in out.out
    assert "--view는 실행 기록을 남기지 않는다" in out.err
    assert not (tmp_path / "runs").exists()


def test_run_view_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main([*RUN_ARGS, "--view", "--headless"])
    assert exc.value.code == 2
    capsys.readouterr()

    bad = ["run", "--config", str(CONFIG), "--seed", "42", "--policies", "random", "--view"]
    assert main(bad) == 2
    assert "scenario.agents" in capsys.readouterr().err

    def broken(self: PygameViewer, fps: int = 60) -> None:
        self.controller.step()
        raise RuntimeError("디스플레이 없음")

    monkeypatch.setattr(PygameViewer, "run", broken)
    assert main([*RUN_ARGS, "--view", "--no-record"]) == 1
    assert "Viewer 실행 중 오류 (tick 1): RuntimeError: 디스플레이 없음" in capsys.readouterr().err


def test_replay_view_plays_without_verifying_or_touching_files(
    recorded: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_dir = Path(shutil.copytree(recorded, tmp_path / "run"))
    before = {p.name: p.read_bytes() for p in run_dir.iterdir()}
    monkeypatch.setattr(PygameViewer, "run", step_through)

    assert main(["replay", str(run_dir), "--view"]) == 0

    out = capsys.readouterr().out
    assert "Viewer 종료" in out and "Tick 140" in out and "검증하지 않았다" in out
    assert "검증 통과" not in out
    assert {p.name: p.read_bytes() for p in run_dir.iterdir()} == before


def test_replay_view_errors(
    tmp_path: Path,
    recorded: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["replay", str(tmp_path / "none"), "--view"]) == 2
    assert "기록을 읽을 수 없다" in capsys.readouterr().err

    def broken(self: PygameViewer, fps: int = 60) -> None:
        raise pygame.error("No available video device")

    monkeypatch.setattr(PygameViewer, "run", broken)
    assert main(["replay", str(recorded), "--view"]) == 1
    assert "No available video device" in capsys.readouterr().err


# ---- T-F11-06 의존성 없음 ----


@pytest.fixture
def no_pygame(monkeypatch: pytest.MonkeyPatch) -> None:
    """`import pygame`이 실패하는 환경. 이미 불러온 Viewer 모듈도 다시 import하게 지운다."""
    monkeypatch.setitem(sys.modules, "pygame", None)
    monkeypatch.delitem(sys.modules, "mas_sandbox.viewer.pygame_viewer")


@pytest.mark.usefixtures("no_pygame")
def test_view_without_pygame_exits_two_with_guidance(
    recorded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-F11-06: Pygame import가 실패하면 `run --view`·`replay --view`는 종료 코드 2와 안내 문구."""
    assert main([*RUN_ARGS, "--view"]) == 2
    err = capsys.readouterr().err
    assert "--view에는 `viewer` 의존성(pygame-ce)이 필요하다" in err
    assert "uv sync --extra viewer" in err

    assert main(["replay", str(recorded), "--view"]) == 2
    assert "`viewer` 의존성" in capsys.readouterr().err
    # --view 없는 명령은 Pygame 없이 그대로 된다.
    assert main(["replay", str(recorded)]) == 0


def test_controller_and_cli_import_without_pygame() -> None:
    """T-F11-06: controller.py(와 CLI)는 Pygame 없이 import된다. 하위 프로세스로 확인한다."""
    code = (
        "import sys; sys.modules['pygame'] = None\n"
        "import mas_sandbox.viewer, mas_sandbox.viewer.controller, mas_sandbox.cli\n"
        "from mas_sandbox.cli import main\n"
        f"sys.exit(main({[*RUN_ARGS, '--view']!r}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=60
    )

    assert result.returncode == 2, result.stderr
    assert "`viewer` 의존성" in result.stderr
    assert result.stdout == ""


def test_importing_the_cli_does_not_load_pygame() -> None:
    code = (
        "import sys, mas_sandbox.cli, mas_sandbox.viewer.controller; print('pygame' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )

    assert result.stdout.strip() == "False"
