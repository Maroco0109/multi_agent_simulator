"""F06 인수 테스트 T-F06-05·06: 정책 격리(DD-30).

- T-F06-05: `policies/*.py`는 `core.models`·`core.actions`·`core.observation`·`core.rng`,
  `core.cooperation`·`core.pathfinding`, 같은
  패키지, 표준 라이브러리만 import한다. 직접 import(AST)와 실제로 올라오는 모듈(새 프로세스)을
  둘 다 본다.
- T-F06-06: 같은 시드의 두 인스턴스는 상태를 공유하지 않는다. 코드에 전역 `random`, `global`,
  클래스·모듈 수준 가변 컨테이너가 없다(AST).
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import mas_sandbox.policies
from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    GridMap,
    Position,
    Resource,
    ResourceType,
    Rules,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import Observation, build_observation, public_rules_from
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies import AgentPolicy, available_policies, make_policy

POLICY_DIR = Path(mas_sandbox.policies.__file__).parent
POLICY_PACKAGE = "mas_sandbox.policies"
ALLOWED_INTERNAL = (
    "mas_sandbox.core.cooperation",
    "mas_sandbox.core.pathfinding",
    "mas_sandbox.core.models",
    "mas_sandbox.core.actions",
    "mas_sandbox.core.observation",
    "mas_sandbox.core.rng",
    POLICY_PACKAGE,
)
FORBIDDEN_LOADED = (
    "mas_sandbox.core.transport",
    "mas_sandbox.core.communication",
    "mas_sandbox.core.engine",
    "mas_sandbox.core.resolver",
    "mas_sandbox.scenarios",
    "mas_sandbox.runner",
    "mas_sandbox.telemetry",
    "mas_sandbox.viewer",
    "mas_sandbox.cli",
)


def policy_files() -> list[Path]:
    return sorted(POLICY_DIR.rglob("*.py"))


def module_name(path: Path) -> str:
    return ".".join([POLICY_PACKAGE, *path.relative_to(POLICY_DIR).with_suffix("").parts])


def _is_allowed(target: str) -> bool:
    if target.split(".")[0] in sys.stdlib_module_names:
        return True
    return any(target == a or target.startswith(a + ".") for a in ALLOWED_INTERNAL)


def forbidden_imports(source: str, module: str) -> list[str]:
    """`module` 소스의 import 중 DD-30 허용 목록 밖인 것.

    `from 패키지 import 이름`은 `패키지.이름`으로 본다. `from mas_sandbox.core import engine`이
    `mas_sandbox.core`만 보고 통과하지 않게 하기 위해서다.
    """
    package_parts = module.split(".")[:-1]
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names if not _is_allowed(alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[: len(package_parts) - node.level + 1]
                origin = ".".join([*base, node.module] if node.module else base)
            else:
                origin = node.module or ""
            if _is_allowed(origin):
                continue
            found.extend(
                f"{origin}.{alias.name}"
                for alias in node.names
                if not _is_allowed(f"{origin}.{alias.name}")
            )
    return found


# T-F06-05 ----------------------------------------------------------------------


def test_policy_modules_import_only_allowed() -> None:
    files = policy_files()
    assert {"__init__", "base", "random_policy", "greedy", "pathfinding"} <= {f.stem for f in files}

    violations = {
        str(f.relative_to(POLICY_DIR)): bad
        for f in files
        if (bad := forbidden_imports(f.read_text(encoding="utf-8"), module_name(f)))
    }

    assert violations == {}


def test_import_checker_detects_forbidden_imports() -> None:
    """검사기가 금지 import를 실제로 잡는지(빈 통과 방지)."""
    source = "\n".join(
        [
            "import json",
            "import random",  # 표준 라이브러리라 import 자체는 허용, 호출은 T-F06-06이 잡는다
            "from mas_sandbox.core.models import Position",
            "from mas_sandbox.core import transport, communication",
            "from mas_sandbox.core import observation, engine",
            "from mas_sandbox.core.resolver import resolve",
            "from mas_sandbox import scenarios",
            "import mas_sandbox.runner.episode",
            "from . import pathfinding",
            "from ..core import resolver",
            "from ..telemetry.recorder import Recorder",
            "import numpy",
        ]
    )

    assert forbidden_imports(source, "mas_sandbox.policies.example") == [
        "mas_sandbox.core.transport",
        "mas_sandbox.core.communication",
        "mas_sandbox.core.engine",
        "mas_sandbox.core.resolver.resolve",
        "mas_sandbox.scenarios",
        "mas_sandbox.runner.episode",
        "mas_sandbox.core.resolver",
        "mas_sandbox.telemetry.recorder.Recorder",
        "numpy",
    ]


def test_importing_policies_does_not_load_engine_or_scenarios() -> None:
    """새 프로세스에서 `mas_sandbox.policies`만 import하면 엔진·리졸버·시나리오가 올라오지 않는다.

    직접 import 검사가 놓치는 간접 경로(허용 모듈이 금지 모듈을 import)까지 막는다.
    """
    code = (
        "import sys, mas_sandbox.policies.cooperation\n"
        "print('\\n'.join(sorted(m for m in sys.modules if m.startswith('mas_sandbox'))))"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, text=True
    ).stdout.split()

    assert "mas_sandbox.policies.greedy" in loaded
    assert [m for m in loaded if m.startswith(FORBIDDEN_LOADED)] == []


# T-F06-06 ----------------------------------------------------------------------

MUTABLE_FACTORIES = frozenset(
    {"list", "dict", "set", "bytearray", "defaultdict", "Counter", "deque", "OrderedDict"}
)
MUTABLE_NODES = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
SHARED_CACHE_DECORATORS = frozenset({"cache", "lru_cache"})  # 인스턴스를 넘어 결과를 공유한다


def _name_of(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_mutable_value(node: ast.expr | None) -> bool:
    if isinstance(node, MUTABLE_NODES):
        return True
    return isinstance(node, ast.Call) and _name_of(node) in MUTABLE_FACTORIES


def _child_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    """함수·클래스가 아닌 복합문(if·try·with·for·while)의 하위 문장 목록."""
    if isinstance(stmt, ast.If | ast.For | ast.AsyncFor | ast.While):
        return [stmt.body, stmt.orelse]
    if isinstance(stmt, ast.With | ast.AsyncWith):
        return [stmt.body]
    if isinstance(stmt, ast.Try | ast.TryStar):
        return [stmt.body, *(h.body for h in stmt.handlers), stmt.orelse, stmt.finalbody]
    return []


def _shared_mutable_assignments(body: list[ast.stmt], where: str) -> list[str]:
    """모듈·클래스 본문(함수 밖)에서 가변 컨테이너를 만드는 대입.

    중첩 클래스와 if·try·with 같은 복합문 안도 본다(함수 본문은 지역 변수라 보지 않는다).
    """
    found: list[str] = []
    for stmt in body:
        if isinstance(stmt, ast.ClassDef):
            found.extend(_shared_mutable_assignments(stmt.body, f"{where}.{stmt.name}"))
            continue
        for block in _child_blocks(stmt):
            found.extend(_shared_mutable_assignments(block, where))
        targets: list[ast.expr]
        value: ast.expr | None
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        else:
            continue
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        # __all__은 import 목록 선언이라 정책 상태가 아니다.
        if names != ["__all__"] and _is_mutable_value(value):
            found.append(f"{where}:{stmt.lineno} {', '.join(names) or '?'}")
    return found


def _is_class_object(node: ast.expr, class_names: frozenset[str]) -> bool:
    """`ClassName`, `type(self)`, `self.__class__`처럼 클래스 객체를 가리키는 식인가."""
    if isinstance(node, ast.Name):
        return node.id in class_names
    if isinstance(node, ast.Call):
        return isinstance(node.func, ast.Name) and node.func.id == "type"
    return isinstance(node, ast.Attribute) and node.attr == "__class__"


def isolation_violations(source: str, where: str = "<src>") -> list[str]:
    """DD-30 위반을 찾는다.

    `random` 모듈 import·사용, `global`·`nonlocal`, 공유되는 가변 컨테이너(모듈·클래스 수준 대입,
    가변 기본 인자), 클래스 속성 대입(`ClassName.x = …`, `type(self).x = …`), 인스턴스를 넘어
    결과를 공유하는 `functools.cache`·`lru_cache`.
    """
    tree = ast.parse(source)
    class_names = frozenset(n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                f"{where}:{node.lineno} import {a.name}"
                for a in node.names
                if a.name.split(".")[0] == "random"
            )
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "random":
            found.append(f"{where}:{node.lineno} from random import")
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "random"
        ):
            found.append(f"{where}:{node.lineno} random.{node.attr}")
        elif isinstance(node, ast.Global | ast.Nonlocal):
            found.append(f"{where}:{node.lineno} {type(node).__name__.lower()}")
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            defaults = [*node.args.defaults, *node.args.kw_defaults]
            if any(_is_mutable_value(d) for d in defaults):
                found.append(f"{where}:{node.lineno} mutable default")
            if not isinstance(node, ast.Lambda):
                found.extend(
                    f"{where}:{node.lineno} @{_name_of(d)}"
                    for d in node.decorator_list
                    if _name_of(d) in SHARED_CACHE_DECORATORS
                )
        elif isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found.extend(
                f"{where}:{node.lineno} class attribute {t.attr}"
                for t in targets
                if isinstance(t, ast.Attribute) and _is_class_object(t.value, class_names)
            )
    found.extend(_shared_mutable_assignments(tree.body, where))
    return found


def test_policy_code_has_no_global_random_or_shared_mutable_state() -> None:
    violations = [
        v
        for f in policy_files()
        for v in isolation_violations(f.read_text(encoding="utf-8"), f.name)
    ]

    assert violations == []


def test_isolation_checker_detects_violations() -> None:
    source = "\n".join(
        [
            "import random",
            "from random import choice",
            "from functools import cache, cached_property",
            "CACHE = {}",
            "SEEN: list[int] = list()",
            "OK = frozenset({1})",
            "__all__ = ['x']",
            "try:",
            "    HIDDEN = []",
            "except ImportError:",
            "    pass",
            "class P:",
            "    memory = []",
            "    policy_id = 'p'",
            "    if True:",
            "        branch = set()",
            "    class Inner:",
            "        table = {k: 1 for k in 'ab'}",
            "    def __init__(self, *, seen=set(), limit=3):",
            "        self.limit = limit",  # 인스턴스 속성은 괜찮다
            "    def decide(self, obs, buf=[]):",
            "        global CACHE",
            "        local = []",  # 함수 안 지역 변수는 괜찮다
            "        P.last = obs",
            "        type(self).count += 1",
            "        self.__class__.first = obs",
            "        return random.choice(local)",
            "    @cache",
            "    def plan(self): ...",
            "    @functools.lru_cache(maxsize=None)",
            "    def plan2(self): ...",
            "    @cached_property",  # 인스턴스마다 따로 저장되므로 괜찮다
            "    def view(self): ...",
        ]
    )

    assert sorted(isolation_violations(source)) == sorted(
        [
            "<src>:1 import random",
            "<src>:2 from random import",
            "<src>:4 CACHE",
            "<src>:5 SEEN",
            "<src>:9 HIDDEN",
            "<src>.P:13 memory",
            "<src>.P:16 branch",
            "<src>.P.Inner:18 table",
            "<src>:19 mutable default",
            "<src>:21 mutable default",
            "<src>:22 global",
            "<src>:24 class attribute last",
            "<src>:25 class attribute count",
            "<src>:26 class attribute first",
            "<src>:27 random.choice",
            "<src>:29 @cache",
            "<src>:31 @lru_cache",
        ]
    )


TILES = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}


def observe(
    energy: int, inventory: int, resources: dict[Position, Resource], rows: list[str]
) -> Observation:
    me = AgentState("agent_01", Position(3, 3), energy, inventory, AgentStatus.ACTIVE)
    grid = GridMap(len(rows[0]), len(rows), tuple(tuple(TILES[c] for c in r) for r in rows))
    rules = Rules(
        max_ticks=200,
        initial_energy=100,
        max_energy=100,
        energy_per_tick=1,
        supply_gain=20,
        vision_radius=2,
    )
    spec = WorldSpec(grid, rules, ("agent_01",), collision_seed=1)
    state = WorldState.create(0, [me], resources)
    return build_observation(spec, state, "agent_01", public_rules_from(spec, 10, 20))


def observation_stream(seed: int, count: int) -> list[Observation]:
    """자원·벽이 바뀌는 관측 `count`개. 자원이 안 보이는 관측이 섞여 Greedy도 난수를 쓴다."""
    rng = DeterministicRng(seed)
    views = []
    for _ in range(count):
        rows = ["".join("#" if rng.randbelow(5) == 0 else "." for _ in range(7)) for _ in range(7)]
        rows[3] = rows[3][:3] + "." + rows[3][4:]
        resources = {}
        if rng.randbelow(3) == 0:
            p = Position(rng.randbelow(7), rng.randbelow(7))
            if rows[p.y][p.x] == ".":
                resources[p] = Resource(rng.choice(tuple(ResourceType)), 1)
        views.append(observe(1 + rng.randbelow(99), rng.randbelow(4), resources, rows))
    return views


def random_moves() -> list[Observation]:
    # 경계가 없는 방에서 모든 정책의 무작위 이동 분기를 실행한다.
    room = ["#######"] * 3 + ["##...##"] + ["#######"] * 3
    return [observe(50, 0, {}, room)] * 10


def actions_of(policy: AgentPolicy, views: list[Observation]) -> list[Action]:
    return [policy.decide(v).action for v in views]


@pytest.mark.parametrize("policy_id", available_policies())
def test_instances_do_not_share_state(policy_id: str) -> None:
    """같은 시드의 A, B 중 A에만 관측 50개를 넣어도 B의 행동열은 새 인스턴스와 같다."""
    a, b, fresh = (make_policy(policy_id) for _ in range(3))
    for policy in (a, b, fresh):
        policy.reset(agent_id="agent_01", seed=2026)
    warmup, probe = observation_stream(1, 50), observation_stream(2, 50)

    warmup.extend(random_moves())
    probe.extend(random_moves())
    actions_of(a, warmup)
    b_actions = actions_of(b, probe)

    assert b_actions == actions_of(fresh, probe)
    # 빈 통과가 아니도록: A의 다음 행동열은 (난수 상태가 달라) B와 다르다.
    assert actions_of(a, probe) != b_actions


@pytest.mark.parametrize("policy_id", available_policies())
def test_interleaved_calls_equal_separate_runs(policy_id: str) -> None:
    """두 Agent의 decide()를 번갈아 불러도 각자 따로 돌린 결과와 같다(호출 순서 무관)."""
    views = observation_stream(3, 60) + random_moves()
    alone = []
    for seed in (5, 6):
        policy = make_policy(policy_id)
        policy.reset(agent_id=f"agent_0{seed}", seed=seed)
        alone.append(actions_of(policy, views))

    p5, p6 = make_policy(policy_id), make_policy(policy_id)
    p5.reset(agent_id="agent_05", seed=5)
    p6.reset(agent_id="agent_06", seed=6)
    together: tuple[list[Action], list[Action]] = ([], [])
    for v in views:
        together[1].append(p6.decide(v).action)  # 일부러 6을 먼저
        together[0].append(p5.decide(v).action)

    assert list(together) == alone
    assert alone[0] != alone[1]
