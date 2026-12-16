"""명령행 인터페이스. 인자 해석과 출력만 맡고, 실제 처리는 각 모듈 함수에 둔다.

종료 코드 규약(F00): 0 성공, 1 실행 중 실패, 2 사용법·입력·설정 오류.
하위 명령 `replay`·`experiment`는 실제 동작과 함께 F10·F09에서 추가한다.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from mas_sandbox import __version__
from mas_sandbox.core.rng import SEED_LIMIT
from mas_sandbox.policies import available_policies
from mas_sandbox.runner import EpisodeResult, EpisodeRunner
from mas_sandbox.scenarios.config import ConfigError, ScenarioConfig, load_scenario_config

PROG = "mas_sandbox"
CONFIG_DIR = Path("configs")
"""`--scenario ID`가 가리키는 `configs/<ID>.toml`의 디렉터리. 현재 디렉터리 기준이다."""

_SCENARIO_ID = re.compile(r"[A-Za-z0-9_-]+")


def _seed(text: str) -> int:
    """0 이상 2^63 미만 십진 정수(DD-12). `int()`가 받는 `+1`·`1_0`·공백·전각 숫자는 거절한다."""
    if not (text.isascii() and text.isdigit()) or int(text) >= SEED_LIMIT:
        raise argparse.ArgumentTypeError(f"0 이상 2^63 미만의 정수여야 한다: {text!r}")
    return int(text)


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
    run.add_argument(
        "--max-ticks", type=int, metavar="N", help="설정의 scenario.max_ticks를 덮어쓴다"
    )
    run.add_argument(
        "--headless",
        action="store_true",
        help="화면 없이 실행한다. 관찰 Viewer(--view)가 생기기 전까지는 항상 headless다",
    )
    return parser


def _config_path(scenario: str | None, config: Path | None) -> Path:
    if config is not None:
        return config
    if scenario is None:
        raise ConfigError("--scenario 또는 --config 중 하나가 필요하다")
    path = CONFIG_DIR / f"{scenario}.toml"
    if not _SCENARIO_ID.fullmatch(scenario) or not path.is_file():
        known = sorted(p.stem for p in CONFIG_DIR.glob("*.toml"))
        raise ConfigError(
            f"알 수 없는 시나리오: {scenario!r} ({path} 없음, "
            f"사용 가능: {', '.join(known) or f'{CONFIG_DIR}에 설정 없음'})"
        )
    return path


def _lineup(text: str) -> tuple[str, ...]:
    lineup = tuple(part.strip() for part in text.split(","))
    if "" in lineup:
        raise ValueError(f"--policies에 빈 정책 id가 있다: {text!r}")
    return lineup


def _load(args: argparse.Namespace) -> tuple[ScenarioConfig, EpisodeRunner]:
    overrides = {} if args.max_ticks is None else {"scenario.max_ticks": args.max_ticks}
    config = load_scenario_config(_config_path(args.scenario, args.config), overrides)
    if args.config is not None and args.scenario is not None and args.scenario != config.name:
        raise ConfigError(
            f"--scenario {args.scenario!r}와 {args.config}의 "
            f"scenario.name({config.name!r})이 다르다"
        )
    runner = EpisodeRunner(config, args.seed, _lineup(args.policies), policy_seed=args.policy_seed)
    return config, runner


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


def _run(args: argparse.Namespace) -> int:
    try:
        config, runner = _load(args)
    except (ValueError, TypeError) as err:  # ConfigError·PolicyConfigError·MapError 포함
        print(f"{PROG} run: 오류: {err}", file=sys.stderr)
        return 2
    try:
        result = runner.run()
    except Exception as err:
        print(
            f"{PROG} run: 실행 중 오류 (tick {runner.state.tick}): {type(err).__name__}: {err}",
            file=sys.stderr,
        )
        return 1
    print(_summary(config, runner, result))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점. 반환값을 프로세스 종료 코드로 쓴다.

    `--help`·`--version`과 argparse가 잡는 사용법 오류(모르는 옵션, 정수가 아닌 시드 등)는
    argparse가 SystemExit(0/2)로 끝낸다. 설정·정책 오류는 2를 돌려준다.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        return _run(args)
    # 하위 명령 없이 실행하면 도움말을 보여 준다.
    parser.print_help()
    return 0
