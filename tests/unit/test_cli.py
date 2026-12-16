"""CLI 인수 테스트: F00(T-F00-01~03, 버전 일관성)과 F07 `run` 명령(T-F07-06·07)."""

import re
from collections.abc import Mapping
from importlib.metadata import version
from pathlib import Path

import pytest

import mas_sandbox
import mas_sandbox.cli as cli_module
import mas_sandbox.core.engine as engine_module
from mas_sandbox.cli import main
from mas_sandbox.core.actions import Action
from mas_sandbox.core.engine import TickResult
from mas_sandbox.core.models import WorldSpec, WorldState
from mas_sandbox.policies import PolicyDecision, RandomPolicy
from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import load_scenario_config


def test_help_exits_zero_and_names_program(capsys: pytest.CaptureFixture[str]) -> None:
    """T-F00-01: --help는 SystemExit(0)이고 출력에 프로그램 이름이 있다."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])

    assert exc_info.value.code == 0
    assert "mas_sandbox" in capsys.readouterr().out


def test_version_prints_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    """T-F00-02: --version 출력은 mas_sandbox.__version__과 같다."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])

    assert exc_info.value.code == 0
    assert capsys.readouterr().out.strip() == mas_sandbox.__version__


def test_unknown_flag_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    """T-F00-03: 모르는 옵션은 SystemExit(2)이고 오류는 stderr로 간다."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--no-such-flag"])

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert "--no-such-flag" in captured.err
    assert captured.out == ""


def test_no_arguments_prints_help_and_returns_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """하위 명령이 없는 동안 인자 없이 실행하면 도움말을 보여 주고 0을 돌려준다."""
    assert main([]) == 0
    assert capsys.readouterr().out.startswith("usage: mas_sandbox")


def test_version_matches_installed_metadata() -> None:
    """__version__과 pyproject.toml의 version이 어긋나지 않는다."""
    assert mas_sandbox.__version__ == version("mas-sandbox")


# F07 `run` 명령 (T-F07-06, T-F07-07) --------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
CHECKSUM = re.compile(r"최종 체크섬 ([0-9a-f]{64})$", re.MULTILINE)
RUN = ["run", "--scenario", "resource_race", "--seed", "42", "--policies", "random,greedy,greedy"]


@pytest.fixture
def in_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`--scenario ID`는 현재 디렉터리의 `configs/<ID>.toml`이다.

    실행 기록(F08)의 기본 위치는 `tmp_path/runs`로 바꿔 저장소에 `runs/`를 남기지 않는다.
    """
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(cli_module, "DEFAULT_OUT", tmp_path / "runs")


def exit_code(argv: list[str]) -> int:
    """argparse 오류(SystemExit)와 main()의 반환값을 같은 종료 코드로 본다."""
    try:
        return main(argv)
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code


def test_run_prints_summary_with_checksum(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-F07-06: 종료 코드 0, 출력에 64자리 hex 체크섬과 Agent별 행이 있다."""
    assert main(RUN) == 0

    out = capsys.readouterr().out
    match = CHECKSUM.search(out)
    assert match is not None, out
    config = load_scenario_config(ROOT / "configs" / "resource_race.toml")
    result = EpisodeRunner(config, 42, ["random", "greedy", "greedy"]).run()
    assert match.group(1) == result.final_checksum
    assert "agent_id  policy  status     inventory  score" in out
    for agent in result.agents:
        assert re.search(
            rf"^{agent.agent_id}\s+{agent.policy_id}\s+{agent.status.name}\s+"
            rf"{agent.inventory}\s+{agent.score}$",
            out,
            re.MULTILINE,
        ), out
    assert f"종료 이유 {result.termination_reason} · Tick {result.ticks_run}/200" in out
    (run_dir,) = (tmp_path / "runs").iterdir()  # 기본으로 기록한다(F08)
    assert out.endswith(f"최종 체크섬 {result.final_checksum}\n기록 {run_dir}\n")


def test_run_options_reach_the_runner(in_repo: None, capsys: pytest.CaptureFixture[str]) -> None:
    """--config, --max-ticks, --policy-seed, --headless가 실행에 반영된다."""
    argv = [
        "run",
        "--config",
        "configs/resource_race.toml",
        "--seed",
        "42",
        "--policies",
        "random, random ,random",
        "--policy-seed",
        "7",
        "--max-ticks",
        "30",
        "--headless",
    ]
    assert main(argv) == 0

    out = capsys.readouterr().out
    config = load_scenario_config(
        ROOT / "configs" / "resource_race.toml", {"scenario.max_ticks": 30}
    )
    expected = EpisodeRunner(config, 42, ["random"] * 3, policy_seed=7).run()
    assert "시나리오 resource_race · 시드 42 · 정책 시드 7" in out
    assert f"Tick {expected.ticks_run}/30" in out
    assert expected.final_checksum in out


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"--policies": "greedy,greedy"}, "정책 2개(greedy, greedy)가 scenario.agents(3)와 다르다"),
        ({"--policies": "foo,greedy,greedy"}, "알 수 없는 정책: 'foo'"),
        ({"--seed": "abc"}, "argument --seed: 0 이상 2^63 미만의 정수여야 한다: 'abc'"),
        ({"--seed": "-1"}, "argument --seed: 0 이상 2^63 미만의 정수여야 한다: '-1'"),
        ({"--scenario": "nope"}, "알 수 없는 시나리오: 'nope' (configs/nope.toml 없음, 사용 가능:"),
        ({"--seed": "9223372036854775808"}, "0 이상 2^63 미만"),
        ({"--seed": "1_0"}, "0 이상 2^63 미만"),
        ({"--policy-seed": "x"}, "argument --policy-seed"),
        ({"--policies": "random,,greedy"}, "빈 정책 id"),
        ({"--max-ticks": "0"}, "scenario.max_ticks = 0: 허용 범위 1~10000"),
        ({"--max-ticks": "many"}, "argument --max-ticks: 0 이상의 정수여야 한다: 'many'"),
        ({"--max-ticks": "1_0"}, "argument --max-ticks: 0 이상의 정수여야 한다"),
        ({"--max-ticks": " 5"}, "argument --max-ticks: 0 이상의 정수여야 한다"),
        ({"--max-ticks": "-5"}, "argument --max-ticks: 0 이상의 정수여야 한다"),
        ({"--seed": "9" * 5000}, "argument --seed: 0 이상 2^63 미만의 정수여야 한다: '999"),
        ({"--scenario": "RESOURCE_RACE"}, "알 수 없는 시나리오: 'RESOURCE_RACE'"),
        ({"--scenario": "../configs/resource_race"}, "알 수 없는 시나리오"),
        ({"--config": "nope.toml"}, "설정 파일이 없다: nope.toml"),
        (
            {"--scenario": "other", "--config": "configs/resource_race.toml"},
            "scenario.name('resource_race')이 다르다",
        ),
    ],
    ids=lambda v: " ".join(f"{k}={val}" for k, val in v.items()) if isinstance(v, dict) else "",
)
def test_run_input_errors_exit_two_with_cause(
    in_repo: None, capsys: pytest.CaptureFixture[str], change: dict[str, str], message: str
) -> None:
    """T-F07-07: 정책 수·이름, 시드 형식·범위, 시나리오, 설정 오류 → 종료 코드 2와 원인 메시지."""
    options = dict(zip(RUN[1::2], RUN[2::2], strict=True)) | change
    argv = ["run", *[item for pair in options.items() for item in pair]]

    assert exit_code(argv) == 2
    captured = capsys.readouterr()
    assert message in captured.err
    assert captured.out == ""


def test_run_without_scenario_or_config_is_usage_error(
    in_repo: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert exit_code(["run", "--seed", "1", "--policies", "random,random,random"]) == 2
    assert "--scenario 또는 --config 중 하나가 필요하다" in capsys.readouterr().err


def test_run_failure_during_episode_exits_one(
    in_repo: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """실행 중 엔진 예외는 종료 코드 1(F00 규약)이고 마지막으로 끝난 Tick을 알린다."""
    original = engine_module.step

    def failing(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult:
        if state.tick == 4:
            raise RuntimeError("boom")
        return original(spec, state, actions)

    monkeypatch.setattr(engine_module, "step", failing)

    assert main(RUN) == 1
    captured = capsys.readouterr()
    assert "실행 중 오류 (tick 4): RuntimeError: boom" in captured.err
    assert captured.out == ""


def test_policy_system_exit_is_a_runtime_failure(
    in_repo: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """정책이 SystemExit(0)을 던지면 BaseException이라 fallback 대상이 아니다(DD-24). 그래도 CLI가
    종료 코드 0(성공)으로 끝나지 않고 실행 실패(1)를 알린다."""

    def exiting(self: object, observation: object) -> PolicyDecision:
        raise SystemExit(0)

    monkeypatch.setattr(RandomPolicy, "decide", exiting)

    assert main(RUN) == 1
    captured = capsys.readouterr()
    assert "실행 중 오류 (tick 0): SystemExit" in captured.err
    assert captured.out == ""


def test_setup_failure_that_is_not_an_input_error_exits_one(
    in_repo: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """정책 reset() 같은 준비 코드의 버그는 입력 오류(2)가 아니라 실행 실패(1)다."""

    def broken_reset(self: object, *, agent_id: str, seed: int) -> None:
        raise RuntimeError("reset bug")

    monkeypatch.setattr(RandomPolicy, "reset", broken_reset)

    assert main(RUN) == 1
    assert "준비 중 오류: RuntimeError: reset bug" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("--llm-budget", "201"),
        ("--llm-budget", "-1"),
        ("--llm-interval", "0"),
        ("--llm-interval", "201"),
        ("--llm-timeout", "0"),
        ("--llm-timeout", "121"),
        ("--llm-mode", "unknown"),
        ("--llm-fallback", "unknown"),
    ],
)
def test_llm_options_reject_invalid_values(flag: str, value: str) -> None:
    assert exit_code([*RUN, flag, value, "--no-record"]) == 2


def test_llm_default_params_and_non_llm_lineup(in_repo: None) -> None:
    args = cli_module.build_parser().parse_args([*RUN[:-1], "llm,greedy,greedy", "--no-record"])
    _, runner, _ = cli_module._load(args)
    assert runner.policy_params == {
        "llm": {
            "model": "mock",
            "mode": "goal",
            "budget": 8,
            "interval": 20,
            "timeout": 30,
            "fallback": "planner",
        }
    }
    args = cli_module.build_parser().parse_args([*RUN, "--no-record"])
    _, runner, _ = cli_module._load(args)
    assert runner.policy_params == {}


def test_llm_recorded_run_prints_usage_and_saves_params(
    in_repo: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    assert (
        main(
            [
                *RUN[:-1],
                "llm,greedy,greedy",
                "--max-ticks",
                "3",
                "--llm-mode",
                "tick",
                "--llm-budget",
                "1",
                "--llm-interval",
                "2",
                "--llm-timeout",
                "5",
                "--llm-fallback",
                "wait",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert re.search(
        r"LLM \S+ · calls=1 · failures=0 · budget_skips=2 · input_tokens=\d+ · output_tokens=\d+",
        out,
    )
    (run_dir,) = (tmp_path / "runs").iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["lineup"][0]["params"] == {
        "model": "mock",
        "mode": "tick",
        "budget": 1,
        "interval": 2,
        "timeout": 5,
        "fallback": "wait",
    }


def test_llm_live_run_receives_params(
    in_repo: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mas_sandbox.viewer.controller import LiveSource, ViewerController

    seen: list[dict[str, object]] = []

    def viewer(controller: ViewerController) -> None:
        assert isinstance(controller.source, LiveSource)
        seen.append(dict(controller.source.runner.policy_params["llm"]))

    monkeypatch.setattr(cli_module, "_load_viewer", lambda prog: viewer)
    assert (
        main(
            [
                *RUN[:-1],
                "llm,greedy,greedy",
                "--view",
                "--no-record",
                "--llm-model",
                "mock",
                "--llm-mode",
                "event",
                "--llm-budget",
                "0",
                "--llm-interval",
                "4",
                "--llm-timeout",
                "6",
                "--llm-fallback",
                "greedy",
            ]
        )
        == 0
    )
    assert seen == [
        {
            "model": "mock",
            "mode": "event",
            "budget": 0,
            "interval": 4,
            "timeout": 6,
            "fallback": "greedy",
        }
    ]
