"""시나리오 설정 로드와 검증(F02, DD-19).

TOML을 표준 라이브러리 `tomllib`로 읽고 기본값 < 설정 파일 < 덮어쓰기 순으로 합친다.
키는 점 경로(`energy.max`)로 다룬다. 알 수 없는 키는 그 경로를, 범위 위반은 키·값·허용
범위를 담은 `ConfigError`를 낸다. 맵에 기대는 값(Agent 수, 탈출구 수, 자원 칸 수)은 맵을
읽어 함께 확인하므로, `load_scenario_config()`가 돌려준 설정으로는 월드를 만들 수 있다.

`ScenarioConfig`를 생성자로 직접 만들면 이 검증을 거치지 않는다. 설정은 항상
`load_scenario_config()`로 만든다.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from mas_sandbox.core.models import Rules
from mas_sandbox.scenarios.maps import MapError, ParsedMap, parse_map_bytes, validate_map

SCENARIOS = ("resource_race",)
"""등록된 시나리오 이름. 두 번째 시나리오는 F14에서 추가한다."""


class ConfigError(ValueError):
    """설정 오류. `key`는 문제가 된 점 경로 키(알 수 있을 때)다."""

    def __init__(self, message: str, *, key: str | None = None):
        self.key = key
        super().__init__(message)


@dataclass(frozen=True)
class _IntKey:
    default: int
    low: int
    high: int | None = None


# 키 표(F02 설계 "설정 키"). `_INT_KEYS`의 순서가 맵과 무관한 정수 키의 검증 순서다.
# `ScenarioConfig.to_dict()`는 따로 적었으므로 키를 더하면 거기에도 더한다(테스트가 확인한다).
_STR_DEFAULTS: dict[str, str] = {
    "scenario.name": "resource_race",
    "scenario.map": "maps/resource_race_01.txt",
}
_INT_KEYS: dict[str, _IntKey] = {
    "scenario.agents": _IntKey(3, 1),  # 위쪽은 맵의 시작 표식 수
    "scenario.max_ticks": _IntKey(200, 1, 10000),
    "energy.initial": _IntKey(100, 1, 10000),  # 위쪽은 energy.max
    "energy.max": _IntKey(100, 1, 10000),
    "energy.per_tick": _IntKey(1, 1),
    "energy.supply_gain": _IntKey(20, 1),
    "vision.radius": _IntKey(3, 1, 20),  # DD-09가 1 이상을 요구
    "resources.supply_cells": _IntKey(8, 0),
    "resources.supply_stack": _IntKey(1, 1),
    "resources.loot_cells": _IntKey(12, 0),
    "resources.loot_stack": _IntKey(1, 1),
    "exits.count": _IntKey(1, 1),  # 위쪽은 맵의 탈출구 후보 수
    "score.loot": _IntKey(10, 0),
    "score.extraction": _IntKey(20, 0),
}
# 위쪽 한계가 다른 값(energy.max)이나 맵에 따라 정해지는 키. 나머지를 확인한 뒤에 본다.
_BOUND_BY_OTHERS = ("energy.initial", "scenario.agents", "exits.count")
KNOWN_KEYS = (*_STR_DEFAULTS, *_INT_KEYS)
"""허용하는 점 경로 키 전체."""
_SECTIONS = frozenset(key.split(".")[0] for key in KNOWN_KEYS)


@dataclass(frozen=True)
class ScoreWeights:
    """resource_race 점수 가중치(PLAN §6.2)."""

    loot: int = 10
    extraction: int = 20


@dataclass(frozen=True)
class ScenarioConfig:
    """검증을 마친 시나리오 설정.

    - `map_ref`: 설정에 적힌 그대로의 맵 경로(설정 파일 기준 상대 경로). 기록용이다.
    - `map_path`: 그 경로를 설정 파일 위치에서 푼 절대 경로. 어디서 읽었는지 알리는 용도다.
    - `parsed_map`·`map_sha256`: 로드할 때 한 번 읽은 맵 파일의 파싱 결과와 원본 바이트의
      SHA-256. 월드 생성은 파일을 다시 읽지 않고 `parsed_map`을 쓴다. 그래서 실험 도중 맵 파일이
      바뀌어도 같은 설정의 에피소드는 같은 격자를 쓰고, 기록의 해시도 실제로 쓴 격자의 것이다.
    """

    name: str
    map_ref: str
    map_path: Path
    parsed_map: ParsedMap = field(repr=False)
    map_sha256: str
    agents: int
    rules: Rules
    supply_cells: int
    supply_stack: int
    loot_cells: int
    loot_stack: int
    exit_count: int
    score: ScoreWeights

    def to_dict(self) -> dict[str, dict[str, int | str]]:
        """설정 파일과 같은 구조의 dict(manifest 기록용).

        같은 설정 파일에 이 dict를 덮어쓰기로 넘기면 같은 설정이 된다.
        """
        return {
            "scenario": {
                "name": self.name,
                "map": self.map_ref,
                "agents": self.agents,
                "max_ticks": self.rules.max_ticks,
            },
            "energy": {
                "initial": self.rules.initial_energy,
                "max": self.rules.max_energy,
                "per_tick": self.rules.energy_per_tick,
                "supply_gain": self.rules.supply_gain,
            },
            "vision": {"radius": self.rules.vision_radius},
            "resources": {
                "supply_cells": self.supply_cells,
                "supply_stack": self.supply_stack,
                "loot_cells": self.loot_cells,
                "loot_stack": self.loot_stack,
            },
            "exits": {"count": self.exit_count},
            "score": {"loot": self.score.loot, "extraction": self.score.extraction},
        }


def _flatten(
    table: Mapping[str, object], prefix: str = "", flat: dict[str, object] | None = None
) -> dict[str, object]:
    """중첩 표를 점 경로 키로 편다. `{"energy": {"max": 1}}` → `{"energy.max": 1}`.

    같은 키가 점 경로(`"energy.max"`)와 중첩 표(`energy.max`)로 두 번 오면 오류다.
    """
    if flat is None:
        flat = {}
    for key, value in table.items():
        if not isinstance(key, str):
            raise ConfigError(f"설정 키는 문자열이어야 한다: {key!r}")
        path = f"{prefix}{key}"
        # 펼치지 않고 값으로 두는 표: 아는 키 자리의 표(타입 오류가 됨)와 모르는 이름의 빈 표
        # (알 수 없는 키 오류가 됨). 아는 절의 빈 표(`[energy]`)만 조용히 넘어간다.
        if isinstance(value, Mapping) and path not in KNOWN_KEYS and (value or path in _SECTIONS):
            _flatten(value, path + ".", flat)
            continue
        if path in flat:
            raise ConfigError(f"설정 키 {path}가 두 번 지정됐다", key=path)
        flat[path] = value
    return flat


def _check_known(values: Mapping[str, object], source: str) -> None:
    for key in values:
        if key not in KNOWN_KEYS:
            raise ConfigError(f"{source}: 알 수 없는 설정 키 {key}", key=key)


def _range_text(low: int, high: int | None) -> str:
    if high is None:
        return f"{low} 이상"
    if high < low:
        return "없음"
    return f"{low}~{high}"


def _int(values: Mapping[str, object], key: str, high: int | None = None, note: str = "") -> int:
    """`key`의 값이 int이고 허용 범위 안인지 확인한다. `high`를 주면 표의 위쪽 대신 쓴다."""
    spec = _INT_KEYS[key]
    value = values[key]
    # bool은 int의 하위 클래스라서 `true`가 1로 통과하지 않게 먼저 막는다.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{key} = {value!r}: 정수여야 한다 ({type(value).__name__})", key=key)
    upper = spec.high if high is None else high
    if value < spec.low or (upper is not None and value > upper):
        raise ConfigError(
            f"{key} = {value}: 허용 범위 {_range_text(spec.low, upper)}{note}", key=key
        )
    return value


def _str(values: Mapping[str, object], key: str) -> str:
    value = values[key]
    if not isinstance(value, str):
        raise ConfigError(f"{key} = {value!r}: 문자열이어야 한다 ({type(value).__name__})", key=key)
    return value


def _load_file(path: Path) -> dict[str, object]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"설정 파일이 없다: {path}") from None
    except OSError as err:
        raise ConfigError(f"설정 파일을 읽을 수 없다: {path} ({err.strerror})") from err
    try:
        # 맵 파일과 같이 UTF-8 BOM을 허용한다.
        table = tomllib.loads(data.decode("utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        raise ConfigError(f"{path}: TOML 형식 오류: {err}") from err
    return _flatten(table)


def _load_map(path: Path, map_ref: str) -> tuple[ParsedMap, str]:
    """맵 파일을 한 번 읽어 파싱 결과와 원본 바이트의 SHA-256을 돌려준다."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError(
            f"scenario.map = {map_ref!r}: 파일이 없다 ({path})", key="scenario.map"
        ) from None
    except OSError as err:
        raise ConfigError(
            f"scenario.map = {map_ref!r}: 읽을 수 없다 ({path}, {err.strerror})",
            key="scenario.map",
        ) from err
    try:
        parsed = parse_map_bytes(data)
    except MapError as err:
        raise ConfigError(f"scenario.map = {map_ref!r}: {err}", key="scenario.map") from err
    return parsed, hashlib.sha256(data).hexdigest()


def load_scenario_config(
    path: Path, overrides: Mapping[str, object] | None = None
) -> ScenarioConfig:
    """`path`의 TOML을 읽어 기본값 < 파일 < `overrides` 순으로 합치고 검증한다.

    `overrides`의 키는 점 경로(`{"scenario.max_ticks": 30}`)나 중첩 표(`{"scenario":
    {"max_ticks": 30}}`) 모두 된다. `scenario.map`은 덮어쓸 때도 설정 파일 기준 상대 경로다.
    """
    file_values = _load_file(path)
    _check_known(file_values, str(path))
    override_values = _flatten(overrides or {})
    _check_known(override_values, "덮어쓰기")

    values: dict[str, object] = {key: spec.default for key, spec in _INT_KEYS.items()}
    values.update(_STR_DEFAULTS)
    values.update(file_values)
    values.update(override_values)

    name = _str(values, "scenario.name")
    if name not in SCENARIOS:
        raise ConfigError(
            f"scenario.name = {name!r}: 등록된 시나리오가 아니다 (허용: {', '.join(SCENARIOS)})",
            key="scenario.name",
        )
    map_ref = _str(values, "scenario.map")

    # 맵과 무관한 범위부터 본다. 맵을 읽기 전에 오타 같은 값 오류를 알려 주려는 것이다.
    ints = {key: _int(values, key) for key in _INT_KEYS if key not in _BOUND_BY_OTHERS}
    ints["energy.initial"] = _int(
        values, "energy.initial", high=ints["energy.max"], note=" (energy.max 이하)"
    )

    # 기록(to_dict)이 다른 컴퓨터에서도 같은 뜻이 되도록 절대 경로는 받지 않는다.
    if Path(map_ref).is_absolute():
        raise ConfigError(
            f"scenario.map = {map_ref!r}: 설정 파일 기준 상대 경로여야 한다", key="scenario.map"
        )
    map_path = (path.parent / map_ref).resolve()
    parsed, map_sha256 = _load_map(map_path, map_ref)
    seat_count = len(parsed.seats)
    exit_candidates = len(parsed.exit_candidates)
    ints["scenario.agents"] = _int(
        values,
        "scenario.agents",
        high=seat_count,
        note=f" (맵 {map_ref}의 시작 표식 {seat_count}개)",
    )
    ints["exits.count"] = _int(
        values,
        "exits.count",
        high=exit_candidates,
        note=f" (맵 {map_ref}의 탈출구 후보 {exit_candidates}개)",
    )
    resource_cells = ints["resources.supply_cells"] + ints["resources.loot_cells"]
    try:
        validate_map(parsed, ints["scenario.agents"], ints["exits.count"], resource_cells)
    except MapError as err:
        raise ConfigError(
            f"scenario.map = {map_ref!r}에서 월드를 만들 수 없다 "
            f"(scenario.agents = {ints['scenario.agents']}, exits.count = {ints['exits.count']}, "
            f"resources.supply_cells + loot_cells = {resource_cells}): {err}"
        ) from err

    return ScenarioConfig(
        name=name,
        map_ref=map_ref,
        map_path=map_path,
        parsed_map=parsed,
        map_sha256=map_sha256,
        agents=ints["scenario.agents"],
        rules=Rules(
            max_ticks=ints["scenario.max_ticks"],
            initial_energy=ints["energy.initial"],
            max_energy=ints["energy.max"],
            energy_per_tick=ints["energy.per_tick"],
            supply_gain=ints["energy.supply_gain"],
            vision_radius=ints["vision.radius"],
        ),
        supply_cells=ints["resources.supply_cells"],
        supply_stack=ints["resources.supply_stack"],
        loot_cells=ints["resources.loot_cells"],
        loot_stack=ints["resources.loot_stack"],
        exit_count=ints["exits.count"],
        score=ScoreWeights(loot=ints["score.loot"], extraction=ints["score.extraction"]),
    )


def scenario_config_path(scenario_id: str, config_dir: Path) -> Path:
    """시나리오 ID(`run --scenario`, 실험의 `experiment.scenario`)를 `config_dir/<ID>.toml`로 푼다.

    ID는 `config_dir`에 실제로 있는 `*.toml` 파일 이름과 정확히 같아야 한다. `path.is_file()`로 보면
    macOS(대소문자 무시 파일 시스템)에서는 `RESOURCE_RACE`도 통과하고 `../x` 같은 경로도 풀린다.
    없으면 사용 가능한 ID를 담은 `ConfigError`다.
    """
    known = sorted(p.stem for p in config_dir.glob("*.toml") if p.is_file())
    if scenario_id not in known:
        raise ConfigError(
            f"알 수 없는 시나리오: {scenario_id!r} ({config_dir / f'{scenario_id}.toml'} 없음, "
            f"사용 가능: {', '.join(known) or f'{config_dir}에 설정 없음'})"
        )
    return config_dir / f"{scenario_id}.toml"
