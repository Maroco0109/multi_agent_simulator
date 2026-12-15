"""F00 인수 테스트 T-F00-04: `python -m mas_sandbox`를 하위 프로세스로 실행한다."""

import subprocess
import sys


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
