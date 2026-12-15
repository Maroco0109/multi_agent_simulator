"""F00 CLI 인수 테스트 (T-F00-01~03)와 버전 일관성 검사."""

from importlib.metadata import version

import pytest

import mas_sandbox
from mas_sandbox.cli import main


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
