"""리플레이와 체크섬 검증(F10, PLAN §3.3·§8.3, DD-21·23).

읽기와 검증을 나눈다.

- `load_run()`은 기록 형식만 본다(DD-23): 파일 존재, JSON, `schema_version`, 키와 값 타입,
  Tick 번호 연속, manifest·summary와 events 줄 수의 일관성, manifest `lineup`의 Agent 구성.
  체크섬·`static_hash` 계산과 상태 전이는 하지 않으므로 엔진 규칙이 바뀐 뒤에도 옛 기록을 읽어
  재생할 수 있다(DD-21 "보기").
- `verify_run()`은 `initial_state.json`의 spec·상태에서 출발해 각 줄의 `submitted_action`으로
  `engine.step()`을 다시 돌리고, 엔진이 정하는 필드(상태, 체크섬, 충돌 우선순위, Agent 결과,
  자원 변화, 종료 여부)를 기록과 비교한다. Agent의 `policy_id`는 manifest `lineup`과 비교한다.
  정책·모델은 부르지 않는다(DD-21 "검증").
- `iter_frames()`는 기록된 상태 스냅샷을 Tick 0부터 돌려준다(F11 Viewer의 재생 데이터).

읽는 쪽의 허용 범위: 파일 최상위(manifest, 초기 상태, events 줄, summary)는 필요한 키만 확인하고
모르는 키는 받는다(F09가 `summary.json`에 `metrics`를 더하면서 `schema_version`을 올리지 않았다).
엔진 입력이 되는 `spec`·`rules`·`public_rules`·`state`는 키 집합이 정확히 같아야 한다. 모르는 키가
있으면 그 뜻을 버린 채 검증하게 되기 때문이다.
"""

from __future__ import annotations

import json
import reprlib
import stat
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, NoReturn, cast

from mas_sandbox.core import engine
from mas_sandbox.core.actions import Action, ActionParseError
from mas_sandbox.core.canonical import (
    canonical_json,
    state_checksum,
    state_to_canonical,
    static_hash,
)
from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.cooperation import CooperationDecision, Proposal
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Direction,
    GridMap,
    Position,
    Resource,
    ResourceType,
    Rules,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import (
    Observation,
    PublicRules,
    TileView,
    build_all,
    build_observation,
    public_rules_from,
)
from mas_sandbox.core.transport import Carrier, TransportSpec, TransportState
from mas_sandbox.runner.cooperation import observe, resolve_turn, role_rule
from mas_sandbox.scenarios.config import ScoreWeights
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.resource_race import score
from mas_sandbox.telemetry import cooperation_log as co_log
from mas_sandbox.telemetry.metrics import compute_metrics
from mas_sandbox.telemetry.recorder import EVENTS, INITIAL_STATE, MANIFEST, SUMMARY
from mas_sandbox.telemetry.schema import (
    ENGINE_AGENT_KEYS,
    SCHEMA_VERSION,
    record_to_dict,
    resource_change_to_dict,
)

_TILES = {"#": TileType.WALL, ".": TileType.EMPTY, "E": TileType.EXIT}
"""`initial_state.json` 격자 문자(F08 `spec_to_dict`의 역)."""

_MANIFEST_STATUSES = ("running", "completed", "failed")
_SUMMARY_STATUSES = ("completed", "failed")

_repr = reprlib.Repr(maxlevel=3, maxlist=8, maxdict=8, maxstring=60, maxother=60).repr

_MESSAGE_LIMIT = 200
"""메시지에 넣는 예외 설명의 최대 글자 수(`_brief`)."""


def _short(value: object) -> str:
    """오류·불일치 메시지에 넣는 값. 큰 상태가 메시지를 덮지 않게 자른다.

    파이썬은 4300자리가 넘는 정수를 문자열로 바꾸지 않는다(`ValueError`). 기록에서 읽은 정수는 JSON
    읽기가 같은 한도로 거르지만, 다시 계산한 값(점수 = 가중치 × 인벤토리)은 한도를 넘을 수 있다.
    그때는 값을 쓰지 않는다.
    """
    try:
        return _repr(value)
    except ValueError:
        return f"<{type(value).__name__}: 4300자리가 넘는 정수가 있어 표시하지 않는다>"


def _brief(err: Exception) -> str:
    """`예외 이름: 메시지`. 메시지에 기록의 값이 통째로 들어 있을 수 있어(지표 함수는 틀린 값의
    repr을 넣는다) `_MESSAGE_LIMIT`자에서 자른다."""
    text = f"{type(err).__name__}: {err}"
    return text if len(text) <= _MESSAGE_LIMIT else text[: _MESSAGE_LIMIT - 1] + "…"


class RunLogError(Exception):
    """읽을 수 없는 기록(DD-23). `path`는 문제가 된 파일(또는 디렉터리), `line`은 1부터 센 줄
    번호다."""

    def __init__(self, path: Path, line: int | None, reason: str) -> None:
        super().__init__(path, line, reason)
        self.path = Path(path)
        self.line = line
        self.reason = reason

    def __str__(self) -> str:
        where = str(self.path) if self.line is None else f"{self.path}:{self.line}"
        return f"{where}: {self.reason}"


@dataclass(frozen=True)
class RecordedRun:
    """`load_run()`이 읽은 실행 기록. 담긴 dict는 파일에서 읽은 그대로이므로 바꾸지 않는다.

    `ticks[k - 1]`은 events의 k번째 줄(Tick k), `states[k - 1]`은 그 줄의 `state`를 읽은
    상태(Tick k를 처리한 뒤)다. `initial`은 `initial_state.json` 전체다(`static_hash`·`state`·
    `checksum`을 검증에 쓴다). `policies`는 manifest `lineup`의 agent_id → policy_id이고 키 순서가
    `spec.agent_ids`와 같다. `partial`은 에피소드 끝까지 기록되지 않은 실행을 `allow_partial`로
    읽었다는 뜻이다.
    """

    run_dir: Path
    manifest: Mapping[str, object]
    policies: Mapping[str, str]
    spec: WorldSpec
    public_rules: PublicRules
    initial_state: WorldState
    initial: Mapping[str, object]
    ticks: tuple[Mapping[str, object], ...]
    states: tuple[WorldState, ...]
    summary: Mapping[str, object] | None
    partial: bool


@dataclass(frozen=True)
class VerifyReport:
    """`verify_run()`의 결과.

    `ticks_checked`는 기록과 일치를 확인한 Tick 수다. 일치하면 events 줄 수와 같고, Tick 불일치면
    `first_mismatch - 1`이다. `first_mismatch`가 0이면 초기 상태(`initial_state.json`)부터 다르다.
    `ok=False`인데 `first_mismatch`가 `None`이면 모든 Tick은 맞고 `summary.json`만 다시 계산한
    결과와 다르다(`fields`가 `summary.`로 시작한다).
    `fields`는 첫 불일치 Tick에서 다른 최상위 필드 이름(검사 순서대로), `detail`은 그중 첫 필드에서
    처음 다른 위치와 두 값이다.
    """

    ok: bool
    ticks_checked: int
    first_mismatch: int | None
    detail: str | None
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReplayFrame:
    """재생 프레임. `state`는 Tick `tick`을 처리한 뒤의 상태이고 `tick == 0`이면 초기 상태다.

    `records`는 그 Tick의 Agent 기록(events 줄의 `agents`, Tick 0이면 빈 tuple),
    `observations`는 그 Tick에 Agent가 받은 관측의 기록(`record_observations`로 기록했을 때만,
    아니면 `None`)이다. Tick k의 관측은 프레임 k-1의 `state`로 만든 것이다(DD-02). 기록되지
    않았으면 `observation_at()`으로 다시 계산한다.
    """

    tick: int
    state: WorldState
    records: tuple[Mapping[str, object], ...]
    observations: Mapping[str, object] | None


class _Bad(Exception):
    """형식 오류. 부른 쪽이 파일·줄 번호를 붙여 `RunLogError`로 바꾼다."""


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"JSON에 쓸 수 없는 값: {name}")


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    doc: dict[str, object] = {}
    for key, value in pairs:
        if key in doc:
            raise ValueError(f"키가 중복된다: {_short(key)}")
        doc[key] = value
    return doc


_DECODER = json.JSONDecoder(object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
"""표준 JSON만 받는다. 파이썬 `json`이 기본으로 받는 `NaN`·`Infinity`와, 뒤 값으로 조용히 덮어쓰는
중복 키를 거절한다(기록기는 둘 다 쓰지 않으므로 있으면 손상이다)."""


def _decode(path: Path, line: int | None, data: bytes) -> object:
    """`data`를 JSON으로 읽는다. 문서 파일(`line is None`)이면 JSON 오류 위치를 줄 번호로 쓴다."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        where = line if line is not None else data.count(b"\n", 0, err.start) + 1
        raise RunLogError(path, where, f"UTF-8로 읽을 수 없다: {err.reason}") from None
    try:
        return _DECODER.decode(text)
    except json.JSONDecodeError as err:
        where = line if line is not None else err.lineno
        raise RunLogError(path, where, f"JSON 오류: {err.msg}") from None
    except (ValueError, RecursionError) as err:
        raise RunLogError(path, line, f"JSON 오류: {err}") from None


def _check_version(doc: Mapping[str, object], path: Path, line: int | None) -> None:
    if "schema_version" not in doc:
        raise RunLogError(path, line, "schema_version 키가 없다")
    version = doc["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise RunLogError(
            path,
            line,
            f"schema_version이 다르다: 기대 {SCHEMA_VERSION}, 실제 {_short(version)}",
        )


def _stat(path: Path) -> int | None:
    """`path`의 파일 종류(`st_mode`). 없으면 `None`, 그 밖의 실패(권한, 이름 길이)는 `RunLogError`.

    `Path.exists()`·`is_dir()`은 "없음" 말고 다른 `OSError`(권한, 너무 긴 이름 등)를 그대로 낸다.
    """
    try:
        return path.stat().st_mode
    except FileNotFoundError:
        return None
    except OSError as err:
        raise RunLogError(path, None, f"확인할 수 없다: {err.strerror or err}") from None


def _read_bytes(path: Path) -> bytes | None:
    """파일 내용. 없으면 `None`, 일반 파일이 아니거나 읽을 수 없으면 `RunLogError`.

    읽기 전에 종류를 본다. FIFO를 열면 쓰는 쪽이 생길 때까지 멈추기 때문이다.
    """
    mode = _stat(path)
    if mode is None:
        return None
    if not stat.S_ISREG(mode):
        raise RunLogError(path, None, "일반 파일이 아니다")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as err:
        raise RunLogError(path, None, f"읽을 수 없다: {err.strerror or err}") from None


def _read_document(path: Path, *, required: bool) -> dict[str, object] | None:
    data = _read_bytes(path)
    if data is None:
        if required:
            raise RunLogError(path, None, "파일이 없다")
        return None
    doc = _decode(path, None, data)
    if not isinstance(doc, dict):
        raise RunLogError(path, None, f"JSON 객체가 아니다: {type(doc).__name__}")
    _check_version(doc, path, None)
    return doc


# ---- 값 검사. 실패하면 `_Bad`(메시지에 어느 값인지 `where`로 적는다) ----


def _obj(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise _Bad(f"{where}: 객체여야 한다, 실제 {_short(value)}")
    return value


def _list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise _Bad(f"{where}: 배열이어야 한다, 실제 {_short(value)}")
    return value


def _int(value: object, where: str) -> int:
    # bool은 int의 하위 클래스라 `isinstance`로는 `true`가 1로 통과한다.
    if type(value) is not int:
        raise _Bad(f"{where}: 정수여야 한다, 실제 {_short(value)}")
    return value


def _str(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise _Bad(f"{where}: 문자열이어야 한다, 실제 {_short(value)}")
    return value


def _bool(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise _Bad(f"{where}: true/false여야 한다, 실제 {_short(value)}")
    return value


def _get(doc: Mapping[str, object], key: str, where: str) -> object:
    if key not in doc:
        raise _Bad(f"{where}에 {key} 키가 없다")
    return doc[key]


def _exact_keys(doc: Mapping[str, object], keys: Sequence[str], where: str) -> None:
    if missing := [k for k in keys if k not in doc]:
        raise _Bad(f"{where}에 키가 없다: {', '.join(missing)}")
    if extra := sorted(k for k in doc if k not in keys):
        raise _Bad(f"{where}에 모르는 키가 있다: {', '.join(map(_short, extra))}")


def _enum[E: (AgentStatus, ResourceType)](kind: type[E], value: object, where: str) -> E:
    name = _str(value, where)
    if name not in kind.__members__:
        allowed = "·".join(kind.__members__)
        raise _Bad(f"{where}: {allowed} 중 하나여야 한다, 실제 {_short(name)}")
    return kind[name]


# ---- 기록 → 모델 ----


def _parse_spec(value: object) -> WorldSpec:
    doc = _obj(value, "spec")
    _exact_keys(doc, ("grid", "rules", "agent_ids", "collision_seed"), "spec")
    rows = [_str(row, "spec.grid의 행") for row in _list(doc["grid"], "spec.grid")]
    if not rows:
        raise _Bad("spec.grid가 비어 있다")
    for y, row in enumerate(rows):
        if bad := sorted(set(row) - _TILES.keys()):
            raise _Bad(f"spec.grid {y}행에 모르는 문자가 있다: {''.join(bad)!r}")
    rules_doc = _obj(doc["rules"], "spec.rules")
    names = [f.name for f in fields(Rules)]
    _exact_keys(rules_doc, names, "spec.rules")
    rules = Rules(**{name: _int(rules_doc[name], f"spec.rules.{name}") for name in names})
    agent_ids = [_str(i, "spec.agent_ids의 값") for i in _list(doc["agent_ids"], "spec.agent_ids")]
    try:
        grid = GridMap(
            width=len(rows[0]),
            height=len(rows),
            tiles=tuple(tuple(_TILES[c] for c in row) for row in rows),
        )
        return WorldSpec(
            grid=grid,
            rules=rules,
            agent_ids=tuple(agent_ids),
            collision_seed=_int(doc["collision_seed"], "spec.collision_seed"),
        )
    except (ValueError, TypeError) as err:
        raise _Bad(f"spec: {err}") from None


def _parse_public_rules(value: object, spec: WorldSpec) -> PublicRules:
    doc = _obj(value, "public_rules")
    names = [f.name for f in fields(PublicRules)]
    _exact_keys(doc, names, "public_rules")
    rules = PublicRules(**{name: _int(doc[name], f"public_rules.{name}") for name in names})
    # 관측을 다시 계산할 때(DD-10) `build_observation()`이 같은 검사로 멈추기 전에 여기서 알린다.
    if rules != public_rules_from(spec, rules.score_loot, rules.score_extraction):
        raise _Bad("public_rules가 spec의 격자·규칙·Agent 수와 다르다")
    return rules


def _parse_state(value: object, spec: WorldSpec, where: str) -> WorldState:
    """정규화 상태 dict(DD-13)를 `WorldState`로. `static` 값은 검증(`verify_run`)에서 비교한다."""
    doc = _obj(value, where)
    _exact_keys(doc, ("static", "tick", "agents", "resources"), where)
    _str(doc["static"], f"{where}.static")
    agents = []
    for i, item in enumerate(_list(doc["agents"], f"{where}.agents")):
        at = f"{where}.agents[{i}]"
        row = _list(item, at)
        if len(row) != 6:
            shape = "[id, x, y, energy, inventory, status]"
            raise _Bad(f"{at}: {shape} 6개여야 한다, 실제 {_short(row)}")
        agent_id, x, y, energy, inventory, status = row
        agents.append(
            AgentState(
                _str(agent_id, f"{at}의 id"),
                Position(_int(x, f"{at}의 x"), _int(y, f"{at}의 y")),
                _int(energy, f"{at}의 energy"),
                _int(inventory, f"{at}의 inventory"),
                _enum(AgentStatus, status, f"{at}의 status"),
            )
        )
    resources: dict[Position, Resource] = {}
    for i, item in enumerate(_list(doc["resources"], f"{where}.resources")):
        at = f"{where}.resources[{i}]"
        row = _list(item, at)
        if len(row) != 4:
            raise _Bad(f"{at}: [x, y, type, amount] 4개여야 한다, 실제 {_short(row)}")
        x, y, kind, amount = row
        position = Position(_int(x, f"{at}의 x"), _int(y, f"{at}의 y"))
        if position in resources:
            raise _Bad(f"{at}: 자원 칸이 중복된다: {list(position)}")
        resources[position] = Resource(
            _enum(ResourceType, kind, f"{at}의 type"), _int(amount, f"{at}의 amount")
        )
    try:
        state = WorldState.create(_int(doc["tick"], f"{where}.tick"), agents, resources)
    except (ValueError, TypeError) as err:
        raise _Bad(f"{where}: {err}") from None
    # 칸 범위는 엔진 규칙이 아니라 격자로 정해진다. 재생(`observation_at`)이 격자 밖 좌표로
    # `IndexError`를 내지 않게 여기서 막는다. 벽·겹침 같은 상태 규칙은 검증(엔진 입력 계약)이
    # 본다.
    for agent in state.agents:
        if not spec.grid.in_bounds(agent.position):
            raise _Bad(
                f"{where}: {_short(agent.agent_id)}의 위치가 격자 밖이다: {list(agent.position)}"
            )
    for position in state.resources:
        if not spec.grid.in_bounds(position):
            raise _Bad(f"{where}: 자원 칸이 격자 밖이다: {list(position)}")
    ids = tuple(a.agent_id for a in state.agents)
    if ids != spec.agent_ids:
        raise _Bad(
            f"{where}의 Agent 목록이 spec.agent_ids와 다르다: "
            f"상태 {list(ids)}, spec {list(spec.agent_ids)}"
        )
    return state


def _parse_lineup(value: object, spec: WorldSpec) -> dict[str, str]:
    """manifest `lineup`(F08)의 agent_id → policy_id. 검증이 events·summary의 `policy_id`를 이
    값과 비교한다(#43).

    항목마다 `agent_id`·`policy_id` 문자열만 보고 다른 키(`policy_version`, `params`)는 받는다.
    기록기는 `spec.agent_ids` 순서로 쓰므로 agent_id 목록이 그와 같아야 한다.
    """
    policies: dict[str, str] = {}
    for i, item in enumerate(_list(value, "manifest.lineup")):
        at = f"manifest.lineup[{i}]"
        entry = _obj(item, at)
        agent_id = _str(_get(entry, "agent_id", at), f"{at}.agent_id")
        if agent_id in policies:
            raise _Bad(f"manifest.lineup에 같은 agent_id가 두 번 있다: {_short(agent_id)}")
        policies[agent_id] = _str(_get(entry, "policy_id", at), f"{at}.policy_id")
    if tuple(policies) != spec.agent_ids:
        raise _Bad(
            "manifest.lineup의 Agent 목록이 spec.agent_ids와 다르다: "
            f"lineup {_short(list(policies))}, spec {_short(list(spec.agent_ids))}"
        )
    return policies


def _check_event(doc: Mapping[str, object], tick: int, spec: WorldSpec) -> WorldState:
    """events 한 줄의 구조. 검증과 재생에 쓰는 키의 타입을 확인하고 그 줄의 상태를 돌려준다."""
    actual = _int(_get(doc, "tick", "줄"), "tick")
    if actual != tick:
        raise _Bad(f"tick 번호가 이어지지 않는다: 기대 {tick}, 실제 {actual}")
    for agent_id in _list(_get(doc, "priority", "줄"), "priority"):
        _str(agent_id, "priority의 값")
    seen: set[str] = set()
    for i, item in enumerate(_list(_get(doc, "agents", "줄"), "agents")):
        entry = _obj(item, f"agents[{i}]")
        agent_id = _str(_get(entry, "agent_id", f"agents[{i}]"), f"agents[{i}].agent_id")
        if agent_id in seen:
            raise _Bad(f"agents에 같은 agent_id가 두 번 있다: {_short(agent_id)}")
        seen.add(agent_id)
        action = _get(entry, "submitted_action", f"agents[{i}]")
        try:
            Action.from_dict(_obj(action, f"agents[{i}].submitted_action"))
        except ActionParseError as err:
            raise _Bad(f"agents[{i}].submitted_action: {err}") from None
    _list(_get(doc, "resource_changes", "줄"), "resource_changes")
    state = _parse_state(_get(doc, "state", "줄"), spec, "state")
    if state.tick != tick:
        raise _Bad(f"state.tick이 줄의 tick과 다르다: 줄 {tick}, state {state.tick}")
    _str(_get(doc, "checksum", "줄"), "checksum")
    _bool(_get(doc, "terminated", "줄"), "terminated")
    reason = _get(doc, "termination_reason", "줄")
    if reason is not None:
        _str(reason, "termination_reason")
    if "observations" in doc:
        _obj(doc["observations"], "observations")
    return state


def _read_events(path: Path) -> tuple[list[dict[str, object]], int | None]:
    """완전한 줄(줄바꿈으로 끝난 줄)의 dict 목록과, 마지막 줄이 잘렸으면 그 줄 번호.

    기록기는 Tick마다 `줄 + "\\n"`을 한 번에 쓰고 flush한다(F08). 줄바꿈 없이 끝난 마지막 조각은
    쓰다가 멈춘 줄이다. 줄바꿈으로 끝났는데 JSON이 깨진 줄은 위치와 상관없이 손상이다.
    """
    data = _read_bytes(path)
    if data is None:
        raise RunLogError(path, None, "파일이 없다")
    parts = data.split(b"\n")
    tail = parts.pop()  # 마지막 줄바꿈 뒤. 정상이면 빈 bytes다.
    lines: list[dict[str, object]] = []
    for number, raw in enumerate(parts, 1):
        doc = _decode(path, number, raw)
        if not isinstance(doc, dict):
            raise RunLogError(path, number, f"JSON 객체가 아니다: {type(doc).__name__}")
        _check_version(doc, path, number)
        lines.append(doc)
    return lines, (len(parts) + 1 if tail else None)


def load_run(run_dir: Path, *, allow_partial: bool = False) -> RecordedRun:
    """`run_dir`의 기록을 읽고 형식을 검사한다(DD-23). 읽을 수 없으면 `RunLogError`.

    - `manifest.json`·`initial_state.json`·`events.jsonl`은 반드시 있어야 한다. `summary.json`은
      중단된 실행이면 없을 수 있어 없으면 `summary=None`이다.
    - 중간 줄의 JSON 오류, `schema_version` 불일치, Tick 번호 불연속은 `allow_partial`과 상관없이
      오류다.
    - 끝까지 기록되지 않은 실행(마지막 줄이 잘렸거나 manifest status가 `running`)은
      "중단된 실행, 마지막 정상 tick=N" 오류다. `allow_partial=True`면 완전한 N줄까지 읽고
      `partial=True`로 돌려준다.
    - `completed`·`failed`인 실행은 summary가 있어야 하고 줄 수가 summary(`ticks_run`·`last_tick`)와
      맞아야 한다. 실패한 실행도 기록된 Tick까지 읽는다.
    - manifest `lineup`은 `agent_id`·`policy_id` 문자열을 가진 객체의 배열이고 agent_id 목록이
      `spec.agent_ids`와 같아야 한다(검증의 정책 배치 기준).
    """
    run_dir = Path(run_dir)
    mode = _stat(run_dir)
    if mode is None:
        raise RunLogError(run_dir, None, "실행 기록 디렉터리가 없다")
    if not stat.S_ISDIR(mode):
        raise RunLogError(run_dir, None, "디렉터리가 아니다")

    manifest_path = run_dir / MANIFEST
    manifest = _read_document(manifest_path, required=True)
    assert manifest is not None  # required=True면 없을 때 RunLogError다.
    try:
        status = _str(_get(manifest, "status", "manifest"), "manifest.status")
        if status not in _MANIFEST_STATUSES:
            allowed = "·".join(_MANIFEST_STATUSES)
            raise _Bad(f"manifest.status: {allowed} 중 하나여야 한다, 실제 {_short(status)}")
        _str(_get(manifest, "engine_version", "manifest"), "manifest.engine_version")
    except _Bad as err:
        raise RunLogError(manifest_path, None, str(err)) from None

    initial_path = run_dir / INITIAL_STATE
    initial = _read_document(initial_path, required=True)
    assert initial is not None
    try:
        spec = _parse_spec(_get(initial, "spec", "initial_state"))
        public_rules = _parse_public_rules(_get(initial, "public_rules", "initial_state"), spec)
        _str(_get(initial, "static_hash", "initial_state"), "static_hash")
        initial_state = _parse_state(_get(initial, "state", "initial_state"), spec, "state")
        if initial_state.tick != 0:
            raise _Bad(f"초기 상태의 tick은 0이어야 한다: {initial_state.tick}")
        _str(_get(initial, "checksum", "initial_state"), "checksum")
    except _Bad as err:
        raise RunLogError(initial_path, None, str(err)) from None
    try:
        policies = _parse_lineup(_get(manifest, "lineup", "manifest"), spec)
    except _Bad as err:
        raise RunLogError(manifest_path, None, str(err)) from None

    events_path = run_dir / EVENTS
    lines, truncated = _read_events(events_path)
    states: list[WorldState] = []
    for number, doc in enumerate(lines, 1):
        try:
            states.append(_check_event(doc, number, spec))
            if number < len(lines) and doc["terminated"] is True:
                raise _Bad("종료된 Tick 뒤에 줄이 더 있다")
        except _Bad as err:
            raise RunLogError(events_path, number, str(err)) from None

    summary_path = run_dir / SUMMARY
    summary = _read_document(summary_path, required=False)
    if summary is not None:
        try:
            summary_status = _str(_get(summary, "status", "summary"), "summary.status")
            if summary_status not in _SUMMARY_STATUSES:
                allowed = "·".join(_SUMMARY_STATUSES)
                raise _Bad(
                    f"summary.status: {allowed} 중 하나여야 한다, 실제 {_short(summary_status)}"
                )
        except _Bad as err:
            raise RunLogError(summary_path, None, str(err)) from None

    n = len(lines)
    if truncated is not None and status != "running" and _ending_count(summary) == n:
        # 기록기는 events를 닫은 뒤 summary·manifest를 쓴다. 끝난 실행의 줄 수가 이미 summary와
        # 맞는데 뒤에 조각이 있으면 쓰다 멈춘 줄이 아니라 나중에 붙은 손상이다.
        raise RunLogError(
            events_path,
            truncated,
            f"끝난 실행(status {status})의 마지막 Tick 뒤에 줄바꿈 없는 조각이 붙어 있다",
        )
    if truncated is not None or status == "running":
        if not allow_partial:
            why = "마지막 줄이 잘렸다" if truncated is not None else "status가 running이다"
            raise RunLogError(
                events_path if truncated is not None else manifest_path,
                truncated,
                f"중단된 실행, 마지막 정상 tick={n} ({why}). "
                f"allow_partial(--allow-partial)이면 tick {n}까지 읽는다",
            )
        partial = True
    else:
        partial = False
        _check_ending(status, summary, lines, manifest_path, summary_path)

    return RecordedRun(
        run_dir=run_dir,
        manifest=manifest,
        policies=policies,
        spec=spec,
        public_rules=public_rules,
        initial_state=initial_state,
        initial=initial,
        ticks=tuple(lines),
        states=tuple(states),
        summary=summary,
        partial=partial,
    )


def _ending_count(summary: Mapping[str, object] | None) -> object:
    """summary가 말하는 events 줄 수(`ticks_run` 또는 `last_tick`). 없으면 `None`."""
    if summary is None:
        return None
    key = "last_tick" if summary.get("status") == "failed" else "ticks_run"
    return summary.get(key)


def _check_ending(
    status: str,
    summary: Mapping[str, object] | None,
    lines: Sequence[Mapping[str, object]],
    manifest_path: Path,
    summary_path: Path,
) -> None:
    """끝난 실행(`completed`·`failed`)의 summary와 events가 서로 맞는지 본다.

    기록기는 events를 닫고 summary를 쓴 뒤 manifest를 마지막에 바꾼다(F08). 그래서 manifest가
    끝났다고 하면 summary가 있어야 하고 같은 status여야 한다.
    """
    if summary is None:
        raise RunLogError(manifest_path, None, f"status가 {status}인데 summary.json이 없다")
    if summary["status"] != status:
        raise RunLogError(
            summary_path,
            None,
            f"summary.status가 manifest.status와 다르다: summary {summary['status']}, "
            f"manifest {status}",
        )
    n = len(lines)
    try:
        if status == "failed":
            last_tick = _int(_get(summary, "last_tick", "summary"), "summary.last_tick")
            if last_tick != n:
                raise _Bad(
                    f"summary.last_tick이 events 줄 수와 다르다: last_tick {last_tick}, 줄 {n}"
                )
            return
        ticks_run = _int(_get(summary, "ticks_run", "summary"), "summary.ticks_run")
        if ticks_run != n:
            raise _Bad(f"summary.ticks_run이 events 줄 수와 다르다: ticks_run {ticks_run}, 줄 {n}")
        if n == 0:
            raise _Bad("완료된 실행인데 events가 비어 있다")
        last = lines[-1]
        if last["terminated"] is not True:
            raise _Bad(f"완료된 실행인데 마지막 줄(tick {n})이 종료되지 않았다")
        final = _str(_get(summary, "final_checksum", "summary"), "summary.final_checksum")
        if final != last["checksum"]:
            raise _Bad(f"summary.final_checksum이 마지막 줄(tick {n})의 checksum과 다르다")
        reason = _get(summary, "termination_reason", "summary")
        if reason != last["termination_reason"]:
            raise _Bad(
                f"summary.termination_reason이 마지막 줄과 다르다: summary {_short(reason)}, "
                f"줄 {_short(last['termination_reason'])}"
            )
    except _Bad as err:
        raise RunLogError(summary_path, None, str(err)) from None


# ---- 검증 ----

_MISSING = object()
"""기록에 없는 키. 비교 메시지에서 `<없음>`으로 쓴다."""


def _show(value: object) -> str:
    return "<없음>" if value is _MISSING else _short(value)


def _key(key: str) -> str:
    """비교 경로에 넣을 키. 기록에서 온 키는 무엇이든 될 수 있어(짝 없는 서로게이트 등) 평범한
    ASCII가 아니면 repr로 쓴다. 그래야 메시지를 터미널에 출력할 수 있다."""
    return key if key.isascii() and key.isprintable() else _short(key)


def _difference(expected: object, recorded: object, path: str) -> tuple[str, object, object] | None:
    """처음 다른 위치와 (재실행 값, 기록 값). 같으면 `None`.

    JSON 값으로 비교하되 `true`와 `1`, `1`과 `1.0`처럼 타입이 다르면 다르다고 본다(파이썬 `==`는
    둘을 같다고 한다).
    """
    if isinstance(expected, dict) and isinstance(recorded, dict):
        for key, value in expected.items():
            found = _difference(value, recorded.get(key, _MISSING), f"{path}.{_key(key)}")
            if found is not None:
                return found
        for key in recorded:
            if key not in expected:
                return f"{path}.{_key(key)}", _MISSING, recorded[key]
        return None
    if isinstance(expected, list) and isinstance(recorded, list):
        for i, (e, r) in enumerate(zip(expected, recorded, strict=False)):
            found = _difference(e, r, f"{path}[{i}]")
            if found is not None:
                return found
        if len(expected) != len(recorded):
            return f"{path}의 길이", len(expected), len(recorded)
        return None
    if type(expected) is type(recorded) and expected == recorded:
        return None
    return path, expected, recorded


def _differences(
    expected: Mapping[str, object], recorded: Mapping[str, object], prefix: str = ""
) -> list[tuple[str, tuple[str, object, object]]]:
    """`expected`의 키 순서대로 다른 최상위 필드와 그 필드에서 처음 다른 위치."""
    return [
        (f"{prefix}{key}", found)
        for key, value in expected.items()
        if (found := _difference(value, recorded.get(key, _MISSING), f"{prefix}{key}")) is not None
    ]


def _mismatch(
    tick: int | None,
    ticks_checked: int,
    differences: Sequence[tuple[str, tuple[str, object, object]]],
) -> VerifyReport:
    path, want, got = differences[0][1]
    place = "초기 상태" if tick == 0 else "summary" if tick is None else f"tick {tick}"
    # policy_id의 기대값은 엔진이 아니라 manifest lineup에서 온다(#43).
    source = "manifest lineup" if path.endswith(".policy_id") and want is not _MISSING else "재실행"
    return VerifyReport(
        ok=False,
        ticks_checked=ticks_checked,
        first_mismatch=tick,
        detail=f"{place} {path}: 기록 {_show(got)}, {source} {_show(want)}",
        fields=tuple(field for field, _ in differences),
    )


def _engine_error(tick: int, field: str, what: str, err: Exception) -> VerifyReport:
    return VerifyReport(
        ok=False,
        ticks_checked=tick - 1,
        first_mismatch=tick,
        detail=f"tick {tick} {field}: {what}: {_brief(err)}",
        fields=(field,),
    )


def _agent_entries(line: Mapping[str, object]) -> list[Mapping[str, object]]:
    """줄의 `agents`. `load_run()`이 객체 배열이고 `agent_id`·`submitted_action`이 맞다고
    확인했다."""
    return cast(list[Mapping[str, object]], line["agents"])


_VERIFIED_AGENT_KEYS = (*ENGINE_AGENT_KEYS, "policy_id")
"""Tick 비교에 쓰는 Agent 항목 키. 엔진이 정하는 키와 manifest `lineup`이 정하는 `policy_id`(#43).
나머지 정책·Runner 필드(`requested_action`, `fallback`, `reason_summary`, `metadata`,
`latency_ns`)는 다시 만들 수 없어 비교하지 않는다."""


def _verified_agents(line: Mapping[str, object]) -> list[dict[str, object]]:
    """기록된 Agent 항목에서 비교할 키(`_VERIFIED_AGENT_KEYS`)만 남긴다."""
    return [
        {key: entry.get(key, _MISSING) for key in _VERIFIED_AGENT_KEYS}
        for entry in _agent_entries(line)
    ]


def _actions(line: Mapping[str, object]) -> dict[str, Action]:
    return {
        cast(str, entry["agent_id"]): Action.from_dict(
            cast(Mapping[str, object], entry["submitted_action"])
        )
        for entry in _agent_entries(line)
    }


def verify_run(run: RecordedRun) -> VerifyReport:
    """기록만으로 엔진을 다시 돌려 기록과 같은지 본다(DD-21). 정책·모델은 부르지 않는다.

    1. 초기 상태(첫 불일치 0): spec으로 계산한 `static_hash`, 초기 상태의 정규화 dict와 체크섬.
    2. Tick k(첫 불일치 k): 직전 상태와 k번째 줄의 `submitted_action`으로 `engine.step()`을 부르고,
       결과를 그 줄의 `state`, `checksum`, `priority`, `agents`(엔진이 정하는 키와, manifest
       `lineup`의 값과 같아야 하는 `policy_id`), `resource_changes`, `terminated`,
       `termination_reason`과 이 순서로 비교한다. 관측이
       기록되어 있으면 직전 상태로 다시 만든 관측(DD-10)과 `observations`도 비교한다. 엔진이
       기록된 행동을 받지 않으면(비활성 Agent의 행동, ACTIVE Agent의 행동 누락 등 DD-08 위반) 그
       Tick의 `agents` 불일치다.
    3. summary(첫 불일치 `None`): 끝까지 기록된 `completed` 실행이면 다시 돌린 최종 상태로
       `summary.json`의 Agent 결과(policy_id, status, inventory, score, survival_ticks)와 종료
       이유·Tick 수·최종 체크섬을 만들고, `metrics`가 있으면 events로 다시 계산한 지표(F09)와
       비교한다. policy_id는 manifest `lineup`의 값이다. 다른 필드 이름은 `summary.` 접두어가
       붙는다. 실패·중단된 실행은 이 단계가 없다.

    `applied_action`이 아니라 `submitted_action`으로 돌리므로 충돌 해소도 함께 검증된다(F08).
    첫 불일치에서 멈춘다.
    """
    spec_hash = static_hash(run.spec)
    initial_expected: dict[str, object] = {
        "static_hash": spec_hash,
        "state": state_to_canonical(spec_hash, run.initial_state),
        "checksum": state_checksum(spec_hash, run.initial_state),
    }
    if differences := _differences(initial_expected, run.initial):
        return _mismatch(0, 0, differences)

    state = run.initial_state
    survival = dict.fromkeys(run.spec.agent_ids, 0)
    for tick, line in enumerate(run.ticks, 1):
        try:
            result = engine.step(run.spec, state, _actions(line))
        except (ValueError, TypeError) as err:  # 엔진 입력 계약(DD-08) 위반
            return _engine_error(tick, "agents", "엔진이 기록된 행동을 받지 않았다", err)
        expected: dict[str, object] = {
            "state": state_to_canonical(spec_hash, result.state),
            "checksum": result.checksum,
            "priority": list(result.priority),
            "agents": [
                {**record_to_dict(record), "policy_id": run.policies[record.agent_id]}
                for record in result.records
            ],
            "resource_changes": [resource_change_to_dict(c) for c in result.resource_changes],
            "terminated": result.terminated,
            "termination_reason": result.termination_reason,
        }
        if "observations" in line:
            # 관측은 Tick 시작 상태의 순수 함수다(DD-10). 기록된 관측이 재생(F11)에 그대로
            # 쓰이므로 검증을 통과한 기록이면 관측도 맞아야 한다.
            try:
                observations = build_all(run.spec, state, run.public_rules)
            except ValueError as err:  # 예: vision_radius < 1(DD-09)
                return _engine_error(tick, "observations", "관측을 다시 만들 수 없다", err)
            expected["observations"] = {
                agent_id: observation.to_dict() for agent_id, observation in observations.items()
            }
        recorded = {**line, "agents": _verified_agents(line)}
        if differences := _differences(expected, recorded):
            return _mismatch(tick, tick - 1, differences)
        for record in result.records:
            survival[record.agent_id] += 1
        state = result.state

    checked = len(run.ticks)
    summary = run.summary
    if run.partial or summary is None or summary["status"] != "completed":
        return VerifyReport(ok=True, ticks_checked=checked, first_mismatch=None, detail=None)
    return _verify_summary(run, summary, state, survival) or VerifyReport(
        ok=True, ticks_checked=checked, first_mismatch=None, detail=None
    )


def _verify_summary(
    run: RecordedRun,
    summary: Mapping[str, object],
    final: WorldState,
    survival: Mapping[str, int],
) -> VerifyReport | None:
    """끝난 실행의 summary를 다시 계산한 값과 비교한다. 다르면 불일치 보고, 같으면 `None`.

    점수 가중치는 `initial_state.json`의 `public_rules`(Runner가 같은 시나리오 값으로 만든다)를
    쓰고, 점수 식은 Runner와 같은 `resource_race.score()`다. `policy_id`는 엔진이 정하지 않으므로
    manifest `lineup`의 값을 기준으로 비교하고 지표도 그 값으로 다시 계산한다(#43). 실험 집계가
    summary의 `policy_id`로 정책별 그룹을 나누기 때문이다.
    """
    weights = ScoreWeights(
        loot=run.public_rules.score_loot, extraction=run.public_rules.score_extraction
    )
    agents = [
        {
            "agent_id": agent.agent_id,
            "policy_id": run.policies[agent.agent_id],
            "status": agent.status.name,
            "inventory": agent.inventory,
            "score": score(agent, weights),
            "survival_ticks": survival[agent.agent_id],
        }
        for agent in final.agents
    ]
    last = run.ticks[-1]
    expected: dict[str, object] = {
        "termination_reason": last["termination_reason"],
        "ticks_run": len(run.ticks),
        "final_checksum": last["checksum"],
        "agents": agents,
    }
    # 기록된 Agent 항목에서 다시 만들 수 있는 키만 비교한다(모르는 키는 받는다).
    keys = ("agent_id", "policy_id", "status", "inventory", "score", "survival_ticks")
    recorded: dict[str, object] = {**summary}
    recorded_agents = summary.get("agents")
    if isinstance(recorded_agents, list):
        recorded["agents"] = [
            {key: entry.get(key, _MISSING) for key in keys} if isinstance(entry, dict) else entry
            for entry in recorded_agents
        ]
    if differences := _differences(expected, recorded, "summary."):
        return _mismatch(None, len(run.ticks), differences)
    if "metrics" not in summary:  # F09 전 기록
        return None
    try:
        metrics = compute_metrics(run.ticks, expected, weights)
    except (ValueError, TypeError, KeyError, OverflowError) as err:
        # 지표에 쓰는 정책 쪽 필드가 깨졌다. `latency_ns`가 정수가 아니면 ValueError, 평균이 float
        # 범위를 넘을 만큼 크면 OverflowError(#44)다. 그 밖의 예외(지표 코드의 버그)는 그대로 낸다.
        return VerifyReport(
            ok=False,
            ticks_checked=len(run.ticks),
            first_mismatch=None,
            detail=f"summary summary.metrics: 지표를 다시 계산할 수 없다: {_brief(err)}",
            fields=("summary.metrics",),
        )
    if differences := _differences({"metrics": metrics}, summary, "summary."):
        return _mismatch(None, len(run.ticks), differences)
    return None


# ---- 재생 ----


def iter_frames(run: RecordedRun) -> Iterator[ReplayFrame]:
    """프레임 0(초기 상태)부터 기록된 마지막 Tick까지. 상태는 기록된 스냅샷 그대로다(DD-21 "보기").

    엔진을 다시 돌리지 않으므로 규칙이 바뀐 뒤에도, 검증에 실패한 기록도 재생할 수 있다.
    """
    yield ReplayFrame(tick=0, state=run.initial_state, records=(), observations=None)
    for tick, (line, state) in enumerate(zip(run.ticks, run.states, strict=True), 1):
        yield ReplayFrame(
            tick=tick,
            state=state,
            records=tuple(_agent_entries(line)),
            # load_run이 있으면 객체인지 확인했다.
            observations=cast(Mapping[str, object] | None, line.get("observations")),
        )


def observation_at(run: RecordedRun, tick: int, agent_id: str) -> Observation:
    """Tick `tick`(1부터)에 `agent_id`가 결정할 때 받은 관측을 다시 계산한다.

    관측은 그 Tick을 시작할 때의 상태, 곧 프레임 `tick - 1`의 상태로 만든다(DD-02). `public_rules`는
    `initial_state.json`의 기록을 쓴다(DD-10). 그 Agent가 Tick 시작에 ACTIVE가 아니었으면
    `build_observation()`처럼 `ValueError`다. `tick`이 1..기록된 Tick 수 밖이면 `IndexError`.
    """
    if not 1 <= tick <= len(run.states):
        raise IndexError(f"기록된 범위 1..{len(run.states)} 밖의 tick이다: {tick}")
    before = run.initial_state if tick == 1 else run.states[tick - 2]
    return build_observation(run.spec, before, agent_id, run.public_rules)


def is_cooperation_run(directory: Path) -> bool:
    return _stat(directory / co_log.HEADER) is not None


class CooperationMismatch(ValueError):
    """읽을 수 있는 협력 기록의 재계산 결과가 다르다."""


def _co_decision(row: dict[str, Any]) -> CooperationDecision:
    raw = row["command"]
    command = Direction[raw] if raw in Direction.__members__ else raw

    def target(value: Any) -> Any:
        return Position(*value) if isinstance(value, list) else value

    proposals = tuple(Proposal(**{**p, "target": target(p["target"])}) for p in row["messages"])
    return CooperationDecision(command, proposals, row["goal"], target(row["target"]), row["role"])


def replay_cooperation(directory: Path) -> co_log.CooperationRun:
    """v1 초기 상태에서 송신 제안과 물리 행동을 재실행한다. 정책은 생성하지 않는다."""
    tick = 0
    try:
        for name in (co_log.HEADER, EVENTS, SUMMARY):
            path = directory / name
            if not stat.S_ISREG(_stat(path) or 0):
                raise RunLogError(path, None, "파일이 없거나 일반 파일이 아니다")
        header = json.loads((directory / co_log.HEADER).read_text(encoding="utf-8"))
        if header["schema_version"] != co_log.VERSION:
            raise ValueError("지원하지 않는 협력 기록 버전")
        raw = header["spec"]
        grid = raw["grid"]
        spec = TransportSpec(
            GridMap(
                grid["width"],
                grid["height"],
                tuple(tuple(TileType[t] for t in row) for row in grid["tiles"]),
            ),
            Rules(**raw["rules"]),
            raw["seed"],
        )
        initial = header["initial"]
        state = TransportState(
            0,
            tuple(
                Carrier(a["agent_id"], Position(*a["position"]), a["energy"])
                for a in initial["agents"]
            ),
            Position(*initial["cargo"]),
            tuple(Position(*p) for p in initial["supplies"]),
        )
        if canonical_json(asdict(state)) != canonical_json(initial):
            raise ValueError("협력 초기 상태 오류")
        config = CooperationConfig(**header["config"])
        group = header["group"]
        rule = role_rule(group)
        limits = config.radio_limits(enabled=group != "A", unlimited=group == "F")
        radio = RadioState()
        checksum = run_id = co_log.digest(header)
        memory: dict[str, dict[Position, TileView]] = {a.agent_id: {} for a in state.agents}
        frames = []
        with (directory / EVENTS).open(encoding="utf-8") as stream:
            for tick, line in enumerate(stream, 1):
                row = json.loads(line)
                if state.reason or row["tick"] != tick:
                    raise CooperationMismatch(f"tick {tick}: 순서 불일치")
                turn = observe(
                    spec, state, radio, limits, tuple(header["schedule"].get(str(tick), ()))
                )
                decisions = {}
                for name, v in turn.views.items():
                    seat = row["seats"][name]
                    turn.views[name] = replace(
                        v,
                        role_rule=rule,
                        memory=tuple(memory[name].values()),
                        assignment=seat["observation"]["assignment"],
                    )
                    memory[name].update((t.position, t) for t in v.tiles)
                    decisions[name] = _co_decision(seat["decision"])
                frame = resolve_turn(spec, turn, decisions, limits)
                expected = co_log.event(frame, tick, run_id, checksum)
                if canonical_json(row) != canonical_json(expected):
                    raise CooperationMismatch(f"tick {tick}: 협력 기록 불일치")
                checksum = str(expected["checksum"])
                frames.append(frame)
                state, radio = frame.state, frame.radio
        if not frames or not state.reason:
            raise CooperationMismatch("협력 기록이 종료 전에 끊겼다")
        saved = json.loads((directory / SUMMARY).read_text(encoding="utf-8"))
        if canonical_json(saved) != canonical_json(co_log.summary(frames[-1], checksum)):
            raise CooperationMismatch("협력 요약 불일치")
        return co_log.CooperationRun(spec, tuple(frames), checksum)
    except CooperationMismatch:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError(f"협력 기록 형식 오류 (tick {tick}): {exc}") from exc
