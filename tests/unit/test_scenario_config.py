"""F02 설정 인수 테스트 (T-F02-05)와 설정 계약 검사."""

import hashlib
import shutil
from pathlib import Path

import pytest

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.models import Rules
from mas_sandbox.scenarios.config import (
    KNOWN_KEYS,
    ConfigError,
    ScenarioConfig,
    ScoreWeights,
    load_scenario_config,
)
from mas_sandbox.scenarios.maps import read_map

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"
DRAFT_MAP = ROOT / "configs" / "maps" / "resource_race_01.txt"


def write_config(tmp_path: Path, body: str) -> Path:
    """`tmp_path`에 설정 파일을 쓰고 기본 맵 경로(`maps/resource_race_01.txt`)에 초안 맵을 둔다."""
    (tmp_path / "maps").mkdir(exist_ok=True)
    shutil.copy(DRAFT_MAP, tmp_path / "maps" / "resource_race_01.txt")
    path = tmp_path / "scenario.toml"
    path.write_text(body, encoding="utf-8")
    return path


# T-F02-05 ---------------------------------------------------------------------


def test_unknown_key_in_file_reports_path(tmp_path: Path) -> None:
    """T-F02-05: 알 수 없는 키 `energy.maxx` → 그 경로를 담은 오류."""
    path = write_config(tmp_path, "[energy]\nmaxx = 50\n")

    with pytest.raises(ConfigError, match="알 수 없는 설정 키 energy.maxx") as info:
        load_scenario_config(path)

    assert info.value.key == "energy.maxx"


def test_unknown_key_in_overrides(tmp_path: Path) -> None:
    path = write_config(tmp_path, "")

    with pytest.raises(ConfigError, match="덮어쓰기: 알 수 없는 설정 키 energy.maxx"):
        load_scenario_config(path, {"energy.maxx": 50})


def test_out_of_range_reports_key_value_and_range(tmp_path: Path) -> None:
    """T-F02-05: `vision.radius = 0` → 키·값·허용 범위를 담은 오류."""
    path = write_config(tmp_path, "[vision]\nradius = 0\n")

    with pytest.raises(ConfigError) as info:
        load_scenario_config(path)

    assert str(info.value) == "vision.radius = 0: 허용 범위 1~20"
    assert info.value.key == "vision.radius"


def test_priority_default_file_override(tmp_path: Path) -> None:
    """T-F02-05: 기본값 < 파일 < 덮어쓰기."""
    path = write_config(tmp_path, "[scenario]\nmax_ticks = 150\n[vision]\nradius = 5\n")

    from_file = load_scenario_config(path)
    overridden = load_scenario_config(path, {"scenario.max_ticks": 30})

    assert (from_file.rules.max_ticks, from_file.rules.vision_radius) == (150, 5)
    assert (overridden.rules.max_ticks, overridden.rules.vision_radius) == (30, 5)
    assert overridden.rules.initial_energy == 100  # 파일·덮어쓰기에 없으면 기본값


# 설정 계약 ----------------------------------------------------------------------


def test_shipped_config_equals_defaults(tmp_path: Path) -> None:
    """`configs/resource_race.toml`은 코드 기본값과 같고, 기본값은 PLAN §6.1·§6.2와 같다."""
    shipped = load_scenario_config(CONFIG)
    defaults = load_scenario_config(write_config(tmp_path, ""))

    assert shipped.to_dict() == defaults.to_dict()
    assert shipped.map_path == DRAFT_MAP.resolve()
    assert shipped == ScenarioConfig(
        name="resource_race",
        map_ref="maps/resource_race_01.txt",
        map_path=DRAFT_MAP.resolve(),
        parsed_map=read_map(DRAFT_MAP),
        map_sha256=hashlib.sha256(DRAFT_MAP.read_bytes()).hexdigest(),
        agents=3,
        rules=Rules(
            max_ticks=200,
            initial_energy=100,
            max_energy=100,
            energy_per_tick=1,
            supply_gain=20,
            vision_radius=3,
        ),
        supply_cells=8,
        supply_stack=1,
        loot_cells=12,
        loot_stack=1,
        exit_count=1,
        score=ScoreWeights(loot=10, extraction=20),
    )


def test_to_dict_covers_every_key() -> None:
    """`to_dict()`는 손으로 적었으므로 키 표와 어긋나지 않는지 확인한다."""
    config = load_scenario_config(CONFIG)
    keys = {f"{section}.{key}" for section, table in config.to_dict().items() for key in table}

    assert keys == set(KNOWN_KEYS)


def test_map_sha256_is_hash_of_file_bytes() -> None:
    config = load_scenario_config(CONFIG)

    assert config.map_sha256 == hashlib.sha256(DRAFT_MAP.read_bytes()).hexdigest()
    assert config.parsed_map == read_map(DRAFT_MAP)


def test_to_dict_round_trip_and_json() -> None:
    """`to_dict()`를 덮어쓰기로 다시 넘기면 같은 설정이고, 정규화 JSON으로 쓸 수 있다(manifest)."""
    config = load_scenario_config(
        CONFIG, {"scenario.agents": 2, "energy.max": 150, "score.loot": 7, "exits.count": 2}
    )

    assert load_scenario_config(CONFIG, config.to_dict()) == config
    assert '"agents":2' in canonical_json(config.to_dict())
    assert config.to_dict()["scenario"]["map"] == "maps/resource_race_01.txt"


def test_nested_and_dotted_overrides_are_equal() -> None:
    """실험 설정 TOML에서 따옴표 없는 `scenario.max_ticks = 30`은 중첩 표가 된다. 둘 다 받는다."""
    dotted = load_scenario_config(CONFIG, {"scenario.max_ticks": 30})
    nested = load_scenario_config(CONFIG, {"scenario": {"max_ticks": 30}})

    assert dotted == nested
    assert dotted.rules.max_ticks == 30


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"scenario.max_ticks": "200"}, "scenario.max_ticks = '200': 정수여야 한다 (str)"),
        ({"scenario.max_ticks": True}, "scenario.max_ticks = True: 정수여야 한다 (bool)"),
        ({"energy.per_tick": 1.5}, "energy.per_tick = 1.5: 정수여야 한다 (float)"),
        ({"scenario.name": 3}, "scenario.name = 3: 문자열이어야 한다 (int)"),
        ({"scenario.max_ticks": 10001}, "scenario.max_ticks = 10001: 허용 범위 1~10000"),
        ({"energy.per_tick": 0}, "energy.per_tick = 0: 허용 범위 1 이상"),
        ({"resources.supply_cells": -1}, "resources.supply_cells = -1: 허용 범위 0 이상"),
        ({"score.loot": -1}, "score.loot = -1: 허용 범위 0 이상"),
        (
            {"energy.initial": 150},
            "energy.initial = 150: 허용 범위 1~100 (energy.max 이하)",
        ),
        (
            {"scenario.agents": 4},
            "scenario.agents = 4: 허용 범위 1~3 (맵 maps/resource_race_01.txt의 시작 표식 3개)",
        ),
        (
            {"exits.count": 5},
            "exits.count = 5: 허용 범위 1~4 (맵 maps/resource_race_01.txt의 탈출구 후보 4개)",
        ),
        (
            {"scenario.name": "survival"},
            "scenario.name = 'survival': 등록된 시나리오가 아니다 (허용: resource_race)",
        ),
    ],
)
def test_invalid_values(override: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_scenario_config(CONFIG, override)

    assert str(info.value) == message


def test_initial_energy_may_equal_max() -> None:
    config = load_scenario_config(CONFIG, {"energy.initial": 1000, "energy.max": 1000})

    assert (config.rules.initial_energy, config.rules.max_energy) == (1000, 1000)


def test_too_many_resource_cells() -> None:
    with pytest.raises(ConfigError, match="월드를 만들 수 없다") as info:
        load_scenario_config(CONFIG, {"resources.supply_cells": 300, "resources.loot_cells": 58})

    assert "자원 칸 358개가 필요하지만 후보 칸은 357개" in str(info.value)


def test_table_given_for_leaf_key(tmp_path: Path) -> None:
    """값 자리에 표가 오면(빈 표 포함) 조용히 무시하지 않고 타입 오류다."""
    path = write_config(tmp_path, "[vision.radius]\n")

    with pytest.raises(ConfigError, match="vision.radius = \\{\\}: 정수여야 한다"):
        load_scenario_config(path)


def test_top_level_non_table_is_unknown(tmp_path: Path) -> None:
    path = write_config(tmp_path, "energy = 5\n")

    with pytest.raises(ConfigError, match="알 수 없는 설정 키 energy$"):
        load_scenario_config(path)


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="설정 파일이 없다"):
        load_scenario_config(tmp_path / "nope.toml")


def test_config_path_is_directory(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="설정 파일을 읽을 수 없다"):
        load_scenario_config(tmp_path)


def test_invalid_toml(tmp_path: Path) -> None:
    path = write_config(tmp_path, "[scenario\n")

    with pytest.raises(ConfigError, match="TOML 형식 오류"):
        load_scenario_config(path)


def test_missing_map_file(tmp_path: Path) -> None:
    path = write_config(tmp_path, '[scenario]\nmap = "maps/none.txt"\n')

    with pytest.raises(ConfigError, match="scenario.map = 'maps/none.txt': 파일이 없다") as info:
        load_scenario_config(path)

    assert info.value.key == "scenario.map"


def test_map_path_is_relative_to_config_file(tmp_path: Path) -> None:
    """맵 경로는 현재 폴더가 아니라 설정 파일 위치 기준이다. 덮어쓰기도 같다."""
    (tmp_path / "other").mkdir()
    shutil.copy(DRAFT_MAP, tmp_path / "other" / "m.txt")
    path = write_config(tmp_path, "")

    config = load_scenario_config(path, {"scenario.map": "other/m.txt"})

    assert config.map_path == (tmp_path / "other" / "m.txt").resolve()
    assert config.map_ref == "other/m.txt"


def test_broken_map_is_config_error(tmp_path: Path) -> None:
    """맵 파싱 오류는 줄·열을 담은 채 `ConfigError`로 바뀐다(CLI는 ConfigError만 잡으면 된다)."""
    path = write_config(tmp_path, '[scenario]\nmap = "bad.txt"\n')
    (tmp_path / "bad.txt").write_text("1..\n.X.\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="scenario.map = 'bad.txt': 줄 2, 열 2"):
        load_scenario_config(path)


def test_same_key_twice_is_error(tmp_path: Path) -> None:
    """점 경로 키와 중첩 표로 같은 키를 두 번 주면 어느 쪽이 이기는지 숨기지 않고 오류다."""
    path = write_config(tmp_path, '"scenario.max_ticks" = 40\n[scenario]\nmax_ticks = 30\n')

    with pytest.raises(ConfigError, match="설정 키 scenario.max_ticks가 두 번 지정됐다"):
        load_scenario_config(path)
    with pytest.raises(ConfigError, match="두 번 지정됐다"):
        load_scenario_config(CONFIG, {"scenario.max_ticks": 40, "scenario": {"max_ticks": 30}})


def test_empty_tables(tmp_path: Path) -> None:
    """아는 절의 빈 표는 괜찮고, 철자가 틀린 빈 표는 알 수 없는 키다."""
    assert load_scenario_config(write_config(tmp_path, "[energy]\n")).rules.max_energy == 100

    with pytest.raises(ConfigError, match="알 수 없는 설정 키 energyy"):
        load_scenario_config(write_config(tmp_path, "[energyy]\n"))
    with pytest.raises(ConfigError, match="덮어쓰기: 알 수 없는 설정 키 energyy"):
        load_scenario_config(CONFIG, {"energyy": {}})


def test_absolute_map_path_rejected(tmp_path: Path) -> None:
    """기록이 다른 컴퓨터에서도 같은 뜻이 되도록 맵 경로는 설정 파일 기준 상대 경로만 받는다."""
    with pytest.raises(ConfigError, match="상대 경로여야 한다"):
        load_scenario_config(CONFIG, {"scenario.map": str(DRAFT_MAP)})


def test_toml_with_bom(tmp_path: Path) -> None:
    path = write_config(tmp_path, "")
    path.write_bytes("\ufeff[vision]\nradius = 4\n".encode())

    assert load_scenario_config(path).rules.vision_radius == 4


def test_map_without_seats_reports_no_valid_range(tmp_path: Path) -> None:
    path = write_config(tmp_path, '[scenario]\nmap = "empty.txt"\n')
    (tmp_path / "empty.txt").write_text("..E\n...\n", encoding="utf-8")

    with pytest.raises(ConfigError) as info:
        load_scenario_config(path)

    assert str(info.value) == "scenario.agents = 3: 허용 범위 없음 (맵 empty.txt의 시작 표식 0개)"
