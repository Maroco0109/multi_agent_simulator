"""`python -m mas_sandbox`를 하위 프로세스로 실행한다: F00 T-F00-04, F07 T-F07-06."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run_module(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mas_sandbox", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_module_help_exits_zero() -> None:
    """T-F00-04: python -m mas_sandbox --help는 종료 코드 0으로 끝난다."""
    result = run_module("--help")

    assert result.returncode == 0, result.stderr
    assert "mas_sandbox" in result.stdout


def test_module_usage_error_exit_code_is_two() -> None:
    """사용법 오류의 종료 코드 2가 __main__을 거쳐 그대로 프로세스 종료 코드가 된다."""
    result = run_module("--no-such-flag")

    assert result.returncode == 2
    assert "--no-such-flag" in result.stderr


def test_module_run_command_exits_zero_with_checksum(tmp_path: Path) -> None:
    """T-F07-06: python -m mas_sandbox run ...이 종료 코드 0과 64자리 hex 체크섬을 낸다."""
    result = subprocess.run(
        [sys.executable, "-m", "mas_sandbox", "run", "--scenario", "resource_race"]
        + ["--seed", "42", "--policies", "random,greedy,greedy", "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        cwd=ROOT,
    )

    assert result.returncode == 0, result.stderr
    assert re.search(r"^최종 체크섬 [0-9a-f]{64}$", result.stdout, re.MULTILINE), result.stdout


def test_module_run_input_error_exit_code_is_two() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "mas_sandbox", "run", "--scenario", "nope"]
        + ["--seed", "42", "--policies", "random,greedy,greedy"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        cwd=ROOT,
    )

    assert result.returncode == 2
    assert "알 수 없는 시나리오: 'nope'" in result.stderr
