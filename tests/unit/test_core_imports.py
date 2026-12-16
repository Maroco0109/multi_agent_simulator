"""F01 인수 테스트 T-F01-07: 코어는 표준 라이브러리와 `mas_sandbox.core`만 import한다."""

import ast
import sys
from pathlib import Path

import mas_sandbox.core

CORE_DIR = Path(mas_sandbox.core.__file__).parent
CORE_PACKAGE = "mas_sandbox.core"


def forbidden_imports(source: str, module: str) -> list[str]:
    """`module`(점 경로) 소스에서 표준 라이브러리도 `mas_sandbox.core`도 아닌 import를 찾는다."""
    package_parts = module.split(".")[:-1]
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # 상대 import는 패키지 경로를 기준으로 절대 경로로 바꿔 검사한다.
                base = package_parts[: len(package_parts) - node.level + 1]
                targets = [".".join([*base, node.module] if node.module else base)]
            else:
                targets = [node.module or ""]
        else:
            continue
        for target in targets:
            top = target.split(".")[0]
            is_core = target == CORE_PACKAGE or target.startswith(CORE_PACKAGE + ".")
            if not (is_core or top in sys.stdlib_module_names):
                found.append(target)
    return found


def test_core_modules_import_only_stdlib_and_core() -> None:
    """T-F01-07: src/mas_sandbox/core/*.py의 import가 표준 라이브러리와 mas_sandbox.core뿐이다."""
    files = sorted(CORE_DIR.rglob("*.py"))
    names = {f.stem for f in files}
    assert {
        "__init__",
        "models",
        "rng",
        "canonical",
        "actions",
        "resolver",
        "observation",
        "engine",
    } <= names

    violations: dict[str, list[str]] = {}
    for f in files:
        # 하위 패키지까지 검사한다. `core/x/__init__.py`의 모듈 경로는 `...core.x.__init__`으로
        # 두어 상대 import가 `core.x` 기준으로 풀리게 한다.
        module = ".".join([CORE_PACKAGE, *f.relative_to(CORE_DIR).with_suffix("").parts])
        if bad := forbidden_imports(f.read_text(encoding="utf-8"), module):
            violations[str(f.relative_to(CORE_DIR))] = bad

    assert violations == {}


def test_checker_detects_forbidden_imports() -> None:
    """검사기가 실제로 금지 import를 잡는지 확인한다(빈 통과 방지)."""
    source = "\n".join(
        [
            "import json, numpy",
            "from mas_sandbox import cli",
            "from mas_sandbox.core.models import Position",
            "from . import rng",
            "from .. import cli",
            "from ..policies import base",
            "import pygame.display",
        ]
    )

    assert forbidden_imports(source, "mas_sandbox.core.example") == [
        "numpy",
        "mas_sandbox",
        "mas_sandbox",
        "mas_sandbox.policies",
        "pygame.display",
    ]
