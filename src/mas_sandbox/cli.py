"""명령행 인터페이스. 인자 해석과 출력만 맡고, 실제 처리는 각 모듈 함수에 둔다.

종료 코드 규약(F00): 0 성공, 1 실행 중 실패, 2 사용법·입력·설정 오류.
하위 명령(run/replay/experiment)은 실제 동작과 함께 F07/F10/F09에서 subparser로 추가한다.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from mas_sandbox import __version__

PROG = "mas_sandbox"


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 진입점. 반환값을 프로세스 종료 코드로 쓴다.

    `--help`·`--version`과 사용법 오류는 argparse가 SystemExit(0/2)로 끝낸다.
    """
    parser = build_parser()
    parser.parse_args(argv)
    # 아직 하위 명령이 없으므로 인자 없이 실행하면 도움말을 보여 준다.
    parser.print_help()
    return 0
