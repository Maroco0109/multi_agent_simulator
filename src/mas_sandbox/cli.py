"""명령행 인터페이스. 인자 해석과 출력만 맡고, 실제 처리는 각 모듈 함수에 둔다.

종료 코드 규약(F00): 0 성공, 1 실행 중 실패(실험은 실패한 에피소드가 하나라도 있으면), 2 사용법·
입력·설정 오류(기록 디렉터리 충돌 포함, DD-22). `replay`는 0 검증 일치, 1 불일치, 2 기록을 읽을 수
없음(DD-23)이다. `--view`(F11)는 `viewer` 의존성이 없으면 2, 창을 정상으로 닫으면 0, Viewer 실행 중
오류면 1이다.
"""

from __future__ import annotations

import argparse
import reprlib
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

from mas_sandbox import __version__
from mas_sandbox.core.models import Rules
from mas_sandbox.core.rng import SEED_LIMIT
from mas_sandbox.policies import available_policies
from mas_sandbox.runner import EpisodeResult, EpisodeRunner
from mas_sandbox.runner.experiment import (
    EpisodeOutcome,
    ExperimentConfig,
    ExperimentResult,
    ExperimentRun,
    load_experiment_config,
    make_experiment_id,
    plan_episodes,
)
from mas_sandbox.scenarios.config import (
    ConfigError,
    ScenarioConfig,
    load_scenario_config,
    scenario_config_path,
)
from mas_sandbox.telemetry import RunRecorder, make_run_id
from mas_sandbox.telemetry.metrics import episode_values
from mas_sandbox.telemetry.replay import RunLogError, load_run, verify_run
from mas_sandbox.viewer.controller import LiveSource, ReplaySource, ViewerController

PROG = "mas_sandbox"
CONFIG_DIR = Path("configs")
"""`--scenario ID`가 가리키는 `configs/<ID>.toml`의 디렉터리. 현재 디렉터리 기준이다."""

DEFAULT_OUT = Path("runs")
"""기록 디렉터리 `<DEFAULT_OUT>/<run_id>/`의 기본 부모. 현재 디렉터리 기준이다(PLAN §8.1)."""

_MAX_DIGITS = len(str(SEED_LIMIT - 1))
"""받는 정수의 최대 자릿수(19). `int()`의 자릿수 제한(4300)에 닿기 전에 거절한다."""


def _now() -> datetime:
    """run_id와 manifest `created_at`의 시각. 테스트가 바꿔 끼워 같은 run_id를 만든다."""
    return datetime.now(UTC)


def _digits(text: str) -> int | None:
    """ASCII 십진 숫자(19자리 이하)면 그 값, 아니면 `None`.

    `int()`가 받는 `+1`·`1_0`·앞뒤 공백·전각 숫자는 받지 않는다.
    """
    if text.isascii() and text.isdigit() and len(text) <= _MAX_DIGITS:
        return int(text)
    return None


def _seed(text: str) -> int:
    """0 이상 2^63 미만 십진 정수(DD-12)."""
    value = _digits(text)
    if value is None or value >= SEED_LIMIT:
        raise argparse.ArgumentTypeError(f"0 이상 2^63 미만의 정수여야 한다: {reprlib.repr(text)}")
    return value


def _count(text: str) -> int:
    """0 이상 십진 정수. 허용 범위는 설정 검증(F02)이 키·값과 함께 알려 준다."""
    value = _digits(text)
    if value is None:
        raise argparse.ArgumentTypeError(f"0 이상의 정수여야 한다: {reprlib.repr(text)}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="결정론적 멀티 에이전트 시뮬레이션 실험 샌드박스",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
        help="버전을 출력하고 종료한다",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    co = commands.add_parser("cooperate", help="협력 시나리오를 실행하고 재생 기록을 저장한다")
    co.add_argument("--group", choices=list("ABCDEF"), default="E")
    co.add_argument("--seed", type=_seed, default=42)
    co.add_argument(
        "--terrain", choices=("fixed", "default", "open", "bottleneck", "rooms"), default="fixed"
    )
    co.add_argument("--depart", choices=list("ABC"), help="이탈할 좌석 (생략 시 이탈 없음)")
    co.add_argument("--at", type=_count, help="이탈 틱 (기본 40)")
    co.add_argument("--out", type=Path, required=True, help="새 기록 디렉터리")
    co.add_argument("--view", action="store_true", help="검증 후 Pygame 재생")

    run = commands.add_parser(
        "run",
        help="에피소드 하나를 실행하고 결과를 요약한다",
        description="에피소드 하나를 끝까지 실행하고 Agent별 결과와 최종 체크섬을 출력한다.",
    )
    run.add_argument(
        "--scenario",
        metavar="ID",
        help=f"{CONFIG_DIR}/<ID>.toml 설정을 쓴다(현재 디렉터리 기준)",
    )
    run.add_argument(
        "--config",
        type=Path,
        metavar="PATH",
        help="이 설정 파일을 쓴다. --scenario를 함께 주면 설정의 scenario.name과 같아야 한다",
    )
    run.add_argument("--seed", type=_seed, required=True, metavar="N", help="루트 시드")
    run.add_argument(
        "--policies",
        required=True,
        metavar="P1,P2,...",
        help=f"좌석 순 정책 id, 쉼표로 구분 (사용 가능: {', '.join(available_policies())})",
    )
    run.add_argument(
        "--policy-seed",
        type=_seed,
        metavar="N",
        help="정책 난수의 루트 시드 (생략하면 --seed와 같다)",
    )
    run.add_argument("--llm-model", default="mock", help="로컬 LLM 모델 이름 (기본 mock)")
    run.add_argument("--llm-mode", choices=("tick", "interval", "goal", "event"), default="goal")
    run.add_argument(
        "--llm-budget",
        type=_count,
        choices=range(201),
        default=8,
        metavar="N",
        help="Agent별 모델 호출 시도 상한 (0~200, 기본 8)",
    )
    run.add_argument(
        "--llm-interval",
        type=_count,
        choices=range(1, 201),
        default=20,
        metavar="N",
        help="interval 모드 호출 간격 (1~200 Tick, 기본 20)",
    )
    run.add_argument(
        "--llm-timeout",
        type=_count,
        choices=range(1, 121),
        default=30,
        metavar="N",
        help="모델 호출 제한 시간 (1~120초, 기본 30)",
    )
    run.add_argument("--llm-fallback", choices=("planner", "wait", "greedy"), default="planner")
    run.add_argument(
        "--max-ticks", type=_count, metavar="N", help="설정의 scenario.max_ticks를 덮어쓴다"
    )
    screen = run.add_mutually_exclusive_group()
    screen.add_argument(
        "--headless",
        action="store_true",
        help="화면 없이 실행한다(기본값)",
    )
    screen.add_argument(
        "--view",
        action="store_true",
        help=(
            "Pygame 창에서 Tick 단위로 관찰한다(viewer 의존성 필요). 실행 기록은 남기지 않는다. "
            "기록하면서 보려면 --view 없이 run한 뒤 replay RUN_DIR --view"
        ),
    )
    run.add_argument(
        "--out",
        type=Path,
        default=None,  # 기본값은 DEFAULT_OUT. --view와 함께 준 것을 알아보려고 None으로 둔다.
        metavar="DIR",
        help=f"실행 기록을 DIR/<run_id>/에 남긴다 (기본 {DEFAULT_OUT}, 이미 있으면 종료 코드 2)",
    )
    run.add_argument("--no-record", action="store_true", help="실행 기록을 남기지 않는다")
    run.add_argument(
        "--record-observations",
        action=argparse.BooleanOptionalAction,
        default=None,  # 주지 않으면 켜짐. --out과 같은 이유로 None으로 둔다.
        help="Tick마다 Agent가 받은 관측을 events.jsonl에 넣는다 (기본 켜짐)",
    )

    experiment = commands.add_parser(
        "experiment",
        help="시드 × lineup × 좌석 회전 반복 실험을 돌리고 CSV로 집계한다",
        description=(
            "실험 설정(TOML)의 시드 목록 × lineup × 좌석 회전을 순서대로 실행하고, "
            "에피소드마다 실행 기록을 남긴 뒤 agents.csv·episodes.csv·summary_by_policy.csv·"
            "paired.csv로 집계한다. "
            "실패한 에피소드가 있으면 나머지를 끝까지 돌리고 종료 코드 1로 끝난다."
        ),
    )
    experiment.add_argument(
        "--config", type=Path, required=True, metavar="PATH", help="실험 설정 파일"
    )
    experiment.add_argument(
        "--dry-run",
        action="store_true",
        help="실행하지 않고 에피소드 목록과 개수만 출력한다",
    )
    experiment.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        metavar="DIR",
        help=f"DIR/exp_<name>_<UTC 시각>/에 기록한다 (기본 {DEFAULT_OUT}, 이미 있으면 종료 코드 2)",
    )

    replay = commands.add_parser(
        "replay",
        help="저장된 실행을 정책 없이 다시 돌려 Tick별 체크섬을 검증한다",
        description=(
            "실행 기록의 초기 상태와 Tick마다 기록된 행동으로 엔진을 다시 돌려, "
            "상태·체크섬·행동 결과가 기록과 같은지 확인한다. 정책과 모델은 부르지 않는다. "
            "종료 코드는 일치 0, 불일치 1, 기록을 읽을 수 없으면 2."
        ),
    )
    replay.add_argument(
        "run_dir", type=Path, metavar="RUN_DIR", help="실행 기록 디렉터리 (예: runs/<run_id>)"
    )
    replay.add_argument(
        "--allow-partial",
        action="store_true",
        help="중단된 실행(마지막 줄이 잘렸거나 status running)을 마지막 정상 Tick까지 검증한다",
    )
    replay.add_argument(
        "--view",
        action="store_true",
        help=(
            "기존 기록은 검증하지 않고 재생한다. 협력 기록은 검증 후 Pygame으로 재생한다. "
            "정책을 부르지 않고 기록 파일을 바꾸지 않는다"
        ),
    )
    return parser


def _config_path(scenario: str | None, config: Path | None) -> Path:
    if config is not None:
        return config
    if scenario is None:
        raise ConfigError("--scenario 또는 --config 중 하나가 필요하다")
    return scenario_config_path(scenario, CONFIG_DIR)


def _lineup(text: str) -> tuple[str, ...]:
    lineup = tuple(part.strip() for part in text.split(","))
    if "" in lineup:
        raise ValueError(f"--policies에 빈 정책 id가 있다: {text!r}")
    return lineup


def _llm_params(args: argparse.Namespace) -> dict[str, dict[str, object]] | None:
    if "llm" not in _lineup(args.policies):
        return None
    return {
        "llm": {
            "model": args.llm_model,
            "mode": args.llm_mode,
            "budget": args.llm_budget,
            "interval": args.llm_interval,
            "timeout": args.llm_timeout,
            "fallback": args.llm_fallback,
        }
    }


def _scenario(args: argparse.Namespace) -> ScenarioConfig:
    """`run`의 설정 파일과 `--max-ticks` 덮어쓰기로 시나리오 설정을 읽는다."""
    overrides = {} if args.max_ticks is None else {"scenario.max_ticks": args.max_ticks}
    config = load_scenario_config(_config_path(args.scenario, args.config), overrides)
    if args.config is not None and args.scenario is not None and args.scenario != config.name:
        raise ConfigError(
            f"--scenario {args.scenario!r}와 {args.config}의 "
            f"scenario.name({config.name!r})이 다르다"
        )
    return config


def _load(args: argparse.Namespace) -> tuple[ScenarioConfig, EpisodeRunner, Path | None]:
    """설정과 Runner를 만든다. 기록하면 기록 디렉터리 경로도 돌려준다(아직 만들지는 않는다)."""
    config = _scenario(args)
    run_dir: Path | None = None
    listeners: list[RunRecorder] = []
    if not args.no_record:
        now = _now()
        out = DEFAULT_OUT if args.out is None else args.out
        run_dir = out / make_run_id(config.name, args.seed, now)
        record_observations = args.record_observations is not False
        listeners.append(
            RunRecorder(run_dir, record_observations=record_observations, created_at=now)
        )
    runner = EpisodeRunner(
        config,
        args.seed,
        _lineup(args.policies),
        policy_seed=args.policy_seed,
        listeners=listeners,
        policy_params=_llm_params(args),
    )
    return config, runner, run_dir


def _table(rows: Sequence[Sequence[str]], right: frozenset[int]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return [
        "  ".join(
            cell.rjust(width) if i in right else cell.ljust(width)
            for i, (cell, width) in enumerate(zip(row, widths, strict=True))
        ).rstrip()
        for row in rows
    ]


def _summary(config: ScenarioConfig, runner: EpisodeRunner, result: EpisodeResult) -> str:
    header = ("agent_id", "policy", "status", "inventory", "score")
    rows = [header] + [
        (a.agent_id, a.policy_id, a.status.name, str(a.inventory), str(a.score))
        for a in result.agents
    ]
    lines = [
        f"시나리오 {config.name} · 시드 {runner.seed} · 정책 시드 {runner.policy_seed}",
        *_table(rows, right=frozenset({3, 4})),
        f"종료 이유 {result.termination_reason} · Tick {result.ticks_run}/{config.rules.max_ticks}",
        f"최종 체크섬 {result.final_checksum}",
    ]
    return "\n".join(lines)


def _load_viewer(prog: str) -> Callable[[ViewerController], None] | None:
    """Pygame 창을 여는 함수. `viewer` 의존성이 없으면 안내를 출력하고 `None`(종료 코드 2)."""
    try:
        from mas_sandbox.viewer.pygame_viewer import run_viewer
    except ImportError as err:
        print(
            f"{prog}: 오류: --view에는 `viewer` 의존성(pygame-ce)이 필요하다. "
            f"`uv sync --extra viewer` 또는 `pip install 'mas-sandbox[viewer]'`로 설치한다 "
            f"({type(err).__name__}: {err})",
            file=sys.stderr,
        )
        return None
    return run_viewer


def _show(
    prog: str, viewer: Callable[[ViewerController], None], controller: ViewerController
) -> int:
    """창을 닫을 때까지 보여 준다. Viewer 안의 오류(Runner 실패, 디스플레이 없음 등)는 1."""
    try:
        viewer(controller)
    except (Exception, SystemExit) as err:
        print(
            f"{prog}: Viewer 실행 중 오류 (tick {controller.frame.tick}): "
            f"{type(err).__name__}: {err}",
            file=sys.stderr,
        )
        return 1
    return 0


def _run_view(args: argparse.Namespace) -> int:
    """`run --view`: 같은 설정·시드의 에피소드를 창에서 진행한다(기록하지 않는다, DD-28)."""
    prog = f"{PROG} run"
    if args.out is not None or args.record_observations is not None:
        print(
            f"{prog}: 오류: --view는 실행 기록을 남기지 않으므로 --out·--record-observations와 "
            "함께 쓸 수 없다. 기록하면서 보려면 --view 없이 run한 뒤 replay RUN_DIR --view",
            file=sys.stderr,
        )
        return 2
    viewer = _load_viewer(prog)
    if viewer is None:
        return 2
    try:
        config = _scenario(args)
        source = LiveSource(
            config,
            args.seed,
            _lineup(args.policies),
            policy_seed=args.policy_seed,
            policy_params=_llm_params(args),
        )
    except ValueError as err:  # ConfigError·PolicyConfigError·MapError, 정책 수·시드 범위
        print(f"{prog}: 오류: {err}", file=sys.stderr)
        return 2
    except Exception as err:
        print(f"{prog}: 준비 중 오류: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    if not args.no_record:
        print(
            f"{prog}: 참고: --view는 실행 기록을 남기지 않는다. 기록하면서 보려면 --view 없이 "
            "run한 뒤 replay RUN_DIR --view",
            file=sys.stderr,
        )
    controller = ViewerController(source)
    code = _show(prog, viewer, controller)
    if code:
        return code
    runner = source.runner
    if runner.result is not None:
        print(_summary(config, runner, runner.result))
    else:
        print(
            f"Viewer 종료 · tick {controller.frame.tick}/{config.rules.max_ticks}에서 닫았다 "
            "(에피소드가 끝나지 않았다)"
        )
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.view:
        return _run_view(args)
    try:
        config, runner, run_dir = _load(args)
    except ValueError as err:  # ConfigError·PolicyConfigError·MapError, 정책 수·시드 범위
        print(f"{PROG} run: 오류: {err}", file=sys.stderr)
        return 2
    except Exception as err:  # 입력이 아니라 준비 코드(정책 생성자·reset 등)의 실패
        print(f"{PROG} run: 준비 중 오류: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    # 기록 시작(디렉터리 생성)을 Tick 진행과 따로 해서 충돌을 입력 오류로 가른다(DD-22).
    try:
        runner.start()
    except FileExistsError:
        print(f"{PROG} run: 오류: 기록 디렉터리가 이미 있다: {run_dir}", file=sys.stderr)
        return 2
    except Exception as err:
        print(f"{PROG} run: 기록 시작 중 오류: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    try:
        result = runner.run()
    except (Exception, SystemExit) as err:
        # 정책이 SystemExit(0)을 던져도 성공(0)으로 끝나지 않게 실행 실패(1)로 바꾼다.
        print(
            f"{PROG} run: 실행 중 오류 (tick {runner.state.tick}): {type(err).__name__}: {err}",
            file=sys.stderr,
        )
        if run_dir is not None:
            # 기록기 자신이 끝맺지 못했을 수도 있어 상태는 manifest의 status로 본다.
            print(f"{PROG} run: 기록 {run_dir}", file=sys.stderr)
        return 1
    print(_summary(config, runner, result))
    for agent_id, policy in runner.policies.items():
        if runner.assignments[agent_id] == "llm":
            usage = " · ".join(
                f"{field}={getattr(policy, field)}"
                for field in ("calls", "failures", "budget_skips", "input_tokens", "output_tokens")
            )
            print(f"LLM {agent_id} · {usage}")
    if run_dir is not None:
        print(f"기록 {run_dir}")
    return 0


def _seed_text(seeds: Sequence[int]) -> str:
    return f"{seeds[0]}" if len(seeds) == 1 else f"{seeds[0]}~{seeds[-1]}"


def _dry_run(config: ExperimentConfig) -> str:
    plans = plan_episodes(config)
    width = max(len(plan.episode_id) for plan in plans)
    counts = {lineup.id: 0 for lineup in config.lineups}
    for plan in plans:
        counts[plan.lineup] += 1
    lines = [
        f"실험 {config.name} · 시나리오 {config.scenario} · "
        f"시드 {_seed_text(config.seeds)} ({len(config.seeds)}개) · "
        f"좌석 회전 {'켜짐' if config.rotate_seats else '꺼짐'}",
        *(f"{plan.episode_id.ljust(width)}  {','.join(plan.policies)}" for plan in plans),
        f"에피소드 {len(plans)}개 ("
        + " · ".join(f"{lineup_id} {n}" for lineup_id, n in counts.items())
        + ")",
    ]
    return "\n".join(lines)


def _progress(total: int) -> Callable[[int, EpisodeOutcome], None]:
    width = len(str(total))

    def report(index: int, outcome: EpisodeOutcome) -> None:
        head = f"[{index + 1:>{width}}/{total}] {outcome.plan.episode_id}"
        if outcome.summary is not None:
            values = episode_values(outcome.summary)
            print(
                f"{head} 완료 · Tick {values['ticks_run']} · team_score {values['team_score']} · "
                f"탈출 {values['extraction_rate']}",
                flush=True,
            )
        else:
            error = outcome.error or {}
            print(f"{head} 실패 · {error.get('type')}: {error.get('message')}", flush=True)

    return report


def _mean(values: Sequence[Fraction]) -> float:
    return float(sum(values, Fraction(0)) / len(values))


def _experiment_summary(config: ExperimentConfig, result: ExperimentResult) -> str:
    episodes = result.episodes
    lines = [
        f"실험 {config.name} · 에피소드 {len(episodes)}개 · "
        f"완료 {len(episodes) - len(result.failed)} · 실패 {len(result.failed)}"
    ]
    header = ("lineup", "episodes", "team_score", "extraction_rate", "secured_loot")
    rows: list[tuple[str, ...]] = [header]
    for lineup in config.lineups:
        values = [
            episode_values(o.summary)
            for o in episodes
            if o.summary is not None and o.plan.lineup == lineup.id
        ]
        if not values:
            rows.append((lineup.id, "0", "-", "-", "-"))
            continue
        rows.append(
            (
                lineup.id,
                str(len(values)),
                f"{_mean([v['team_score'] for v in values]):.2f}",
                f"{_mean([v['extraction_rate'] for v in values]):.3f}",
                f"{_mean([v['total_secured_loot'] for v in values]):.2f}",
            )
        )
    lines.extend(_table(rows, right=frozenset({1, 2, 3, 4})))
    for row in result.paired:
        stats = row.stats
        if stats.n == 0:
            lines.append(f"비교 {row.comparison.b} − {row.comparison.a} {row.metric}: 짝 없음")
            continue
        lines.append(
            f"비교 {row.comparison.b} − {row.comparison.a} {row.metric}: "
            f"차이 평균 {stats.mean_diff:+.3f} (n={stats.n}, "
            f"큼 {stats.b_greater} · 같음 {stats.ties} · 작음 {stats.b_less}, "
            f"부호 검정 p={stats.sign_test_p:.4g})"
        )
    return "\n".join(lines)


def _experiment(args: argparse.Namespace) -> int:
    prog = f"{PROG} experiment"
    try:
        config = load_experiment_config(args.config, CONFIG_DIR)
    except ValueError as err:  # ConfigError·MapError
        print(f"{prog}: 오류: {err}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(_dry_run(config))
        return 0

    now = _now()
    exp_dir = args.out / make_experiment_id(config.name, now)
    plans = plan_episodes(config)
    run = ExperimentRun(
        config,
        exp_dir,
        config_file=args.config,
        created_at=now,
        on_episode=_progress(len(plans)),
    )
    try:
        run.start()
    except FileExistsError:
        print(f"{prog}: 오류: 실험 디렉터리가 이미 있다: {exp_dir}", file=sys.stderr)
        return 2
    except Exception as err:
        print(f"{prog}: 기록 시작 중 오류: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    try:
        result = run.run()
    except (Exception, SystemExit) as err:
        print(f"{prog}: 실험 중단: {type(err).__name__}: {err}", file=sys.stderr)
        print(f"{prog}: 기록 {exp_dir}", file=sys.stderr)
        return 1
    print(_experiment_summary(config, result))
    print(f"기록 {exp_dir}")
    if result.failed:
        for outcome in result.failed:
            error = outcome.error or {}
            print(
                f"{prog}: 실패한 에피소드 {outcome.plan.episode_id}: "
                f"{error.get('type')}: {error.get('message')}",
                file=sys.stderr,
            )
        return 1
    return 0


def _safe(text: object) -> str:
    """출력할 수 있는 문자열. 기록에서 온 문자열에 짝 없는 서로게이트가 있어도 출력에서 죽지 않게
    이스케이프한다(`\\udcff`)."""
    return str(text).encode("utf-8", "backslashreplace").decode("utf-8")


def _cooperate(args: argparse.Namespace) -> int:
    from mas_sandbox.scenarios.cooperation import load_cooperation_config
    from mas_sandbox.scenarios.cooperation_maps import generate_world, parse_world
    from mas_sandbox.telemetry.recorder import record_cooperation
    from mas_sandbox.telemetry.replay import CooperationMismatch, replay_cooperation

    try:
        if args.command == "cooperate":
            if args.at is not None and not args.depart:
                raise ValueError("--at에는 --depart가 필요하다")
            config = load_cooperation_config(CONFIG_DIR / "cooperation.toml")
            if args.terrain == "fixed":
                text = (CONFIG_DIR / "maps/cooperation_01.txt").read_text(encoding="utf-8")
                spec, initial = parse_world(text, args.seed)
                # The frozen map parser supplies geometry. CLI rules come from the same
                # config as generated worlds, including each carrier's starting energy.
                rules = Rules(
                    config.max_ticks,
                    config.initial_energy,
                    config.max_energy,
                    config.energy_per_tick,
                    config.supply_gain,
                    config.vision_radius,
                )
                spec = replace(spec, rules=rules)
                initial = replace(
                    initial,
                    agents=tuple(replace(a, energy=rules.initial_energy) for a in initial.agents),
                )
            else:
                spec, initial = generate_world(config, args.seed, args.terrain)
            schedule = {(40 if args.at is None else args.at): (args.depart,)} if args.depart else {}
            directory = args.out
            record_cooperation(directory, spec, initial, config, args.group, schedule)
        else:
            directory = args.run_dir
            if args.allow_partial:
                raise ValueError("협력 기록은 완료된 판만 검증할 수 있다")
        run = replay_cooperation(directory)
    except CooperationMismatch as exc:
        print(_safe(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, RunLogError) as exc:
        print(_safe(exc), file=sys.stderr)
        return 2
    last = run.frames[-1]
    print(
        f"cooperation OK / {directory} / tick {last.state.tick} / "
        f"{last.state.reason} / {run.checksum}"
    )
    if args.view:
        try:
            from mas_sandbox.viewer.cooperation import play
        except ImportError:
            print("Pygame 필요: uv sync --extra viewer", file=sys.stderr)
            return 2
        try:
            play(run.spec, run.frames)
        except Exception as exc:
            print(_safe(exc), file=sys.stderr)
            return 1
    return 0


def _replay(args: argparse.Namespace) -> int:
    from mas_sandbox.telemetry.replay import is_cooperation_run

    prog = f"{PROG} replay"
    try:
        if is_cooperation_run(args.run_dir):
            return _cooperate(args)
    except RunLogError as err:
        print(_safe(f"{prog}: 기록을 읽을 수 없다: {err}"), file=sys.stderr)
        return 2
    viewer = _load_viewer(prog) if args.view else None
    if args.view and viewer is None:
        return 2
    try:
        run = load_run(args.run_dir, allow_partial=args.allow_partial)
    except RunLogError as err:
        print(_safe(f"{prog}: 기록을 읽을 수 없다: {err}"), file=sys.stderr)
        return 2
    if viewer is not None:
        # 보기는 검증하지 않는다(DD-21 "보기"). 검증에 실패하는 기록, 규칙이 바뀐 옛 기록도
        # 재생된다.
        try:
            controller = ViewerController(ReplaySource(run))
        except Exception as err:
            print(_safe(f"{prog}: 재생 준비 중 오류: {type(err).__name__}: {err}"), file=sys.stderr)
            return 1
        code = _show(prog, viewer, controller)
        if code == 0:
            print(
                _safe(f"기록 {args.run_dir} · Tick {len(run.ticks)} · Viewer 종료")
                + " (검증하지 않았다. 검증은 --view 없이 replay)"
            )
        return code
    engine_version = run.manifest["engine_version"]
    if engine_version != __version__:
        print(
            _safe(
                f"{prog}: 경고: 기록의 engine_version이 현재 버전과 다르다: "
                f"기록 {engine_version}, 현재 {__version__}. "
                "규칙이 바뀌었으면 검증이 실패할 수 있다"
            ),
            file=sys.stderr,
        )
    status = run.manifest["status"]
    ticks = len(run.ticks)
    print(
        _safe(f"기록 {args.run_dir} · status {status} · Tick {ticks}")
        + (f" (중단된 실행, tick {ticks}까지)" if run.partial else "")
    )
    report = verify_run(run)
    if report.ok:
        final = run.ticks[-1]["checksum"] if run.ticks else run.initial["checksum"]
        print(f"검증 통과 · 초기 상태와 Tick {report.ticks_checked}개 모두 기록과 같다")
        print(_safe(f"최종 체크섬 {final}"))
        return 0
    where = (
        "summary가 다시 계산한 결과와 다르다"
        if report.first_mismatch is None
        else f"첫 불일치 tick {report.first_mismatch}"
    )
    print(
        f"검증 실패 · {where} · "
        f"다른 필드 {', '.join(report.fields)} · 일치한 Tick {report.ticks_checked}개"
    )
    print(_safe(report.detail))
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점. 반환값을 프로세스 종료 코드로 쓴다.

    `--help`·`--version`과 argparse가 잡는 사용법 오류(모르는 옵션, 정수가 아닌 시드 등)는
    argparse가 SystemExit(0/2)로 끝낸다. 설정·정책 오류는 2를 돌려준다.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "cooperate":
        return _cooperate(args)
    if args.command == "run":
        return _run(args)
    if args.command == "experiment":
        return _experiment(args)
    if args.command == "replay":
        return _replay(args)
    # 하위 명령 없이 실행하면 도움말을 보여 준다.
    parser.print_help()
    return 0
