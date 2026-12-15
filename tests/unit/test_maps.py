"""F02 맵 인수 테스트 (T-F02-01~T-F02-04)와 맵 도구 검사."""

from pathlib import Path

import pytest

from mas_sandbox.core.models import Position, TileType
from mas_sandbox.scenarios.maps import (
    MapError,
    ParsedMap,
    distances_from,
    parse_map,
    read_map,
    resource_candidates,
    validate_map,
)

ROOT = Path(__file__).resolve().parents[2]
DRAFT_MAP = ROOT / "configs" / "maps" / "resource_race_01.txt"


@pytest.fixture(scope="module")
def draft() -> ParsedMap:
    return read_map(DRAFT_MAP)


def count_tiles(parsed: ParsedMap, tile: TileType) -> int:
    return sum(t is tile for row in parsed.grid.tiles for t in row)


# T-F02-01 ---------------------------------------------------------------------


def test_parse_draft_map(draft: ParsedMap) -> None:
    """T-F02-01: 20×20, 시작점 3개(좌석순), 탈출구 후보 4개((y,x)순), 벽 36칸."""
    assert (draft.grid.width, draft.grid.height) == (20, 20)
    assert draft.starts == (Position(2, 2), Position(17, 2), Position(2, 17))
    assert draft.seats == (1, 2, 3)
    assert draft.exit_candidates == (
        Position(10, 0),
        Position(0, 10),
        Position(19, 10),
        Position(10, 19),
    )
    assert count_tiles(draft, TileType.WALL) == 36


def test_markers_are_empty_tiles(draft: ParsedMap) -> None:
    """탈출구 후보와 시작점은 격자에서 EMPTY다. 실제 탈출구는 월드 생성이 정한다(DD-17)."""
    assert count_tiles(draft, TileType.EXIT) == 0
    for p in (*draft.starts, *draft.exit_candidates):
        assert draft.grid.tile_at(p) is TileType.EMPTY
    assert count_tiles(draft, TileType.EMPTY) == 400 - 36


def test_start_of_by_seat() -> None:
    parsed = parse_map("3.1\n...\n")

    assert parsed.seats == (1, 3)
    assert parsed.starts == (Position(2, 0), Position(0, 0))
    assert parsed.start_of(3) == Position(0, 0)
    with pytest.raises(KeyError):
        parsed.start_of(2)


def test_line_endings_and_trailing_blank_lines() -> None:
    """`\\r\\n` 줄 끝과 파일 끝의 빈 줄은 같은 맵이 된다."""
    assert parse_map("1.E\r\n...\r\n") == parse_map("1.E\n...\n\n\n") == parse_map("1.E\n...")


# T-F02-02 ---------------------------------------------------------------------


def test_ragged_line_reports_line_number() -> None:
    """T-F02-02: 길이가 다른 줄 → 그 줄 번호를 담은 MapError."""
    with pytest.raises(MapError, match="줄 3") as info:
        parse_map("1..\n...\n..\n...\n")

    assert info.value.line == 3
    assert "첫 줄 길이 3" in str(info.value)


def test_disallowed_char_reports_line_and_column() -> None:
    """T-F02-02: 허용하지 않는 문자 X → 줄·열을 담은 MapError."""
    with pytest.raises(MapError, match="줄 2, 열 4") as info:
        parse_map("1....\n...X.\n")

    assert (info.value.line, info.value.column) == (2, 4)
    assert "'X'" in str(info.value)
    assert "x=3, y=1" in str(info.value)


@pytest.mark.parametrize("char", ["0", " ", "e", "\t"])
def test_other_disallowed_chars(char: str) -> None:
    with pytest.raises(MapError, match="허용하지 않는 문자"):
        parse_map(f"1.{char}\n")


def test_duplicate_seat() -> None:
    with pytest.raises(MapError, match="시작 표식 2가 중복") as info:
        parse_map("1.2\n2..\n")

    assert (info.value.line, info.value.column) == (2, 1)
    assert "처음: 줄 1, 열 3" in str(info.value)


@pytest.mark.parametrize("text", ["", "\n", "\n\n"])
def test_empty_map(text: str) -> None:
    with pytest.raises(MapError, match="맵이 비어 있다"):
        parse_map(text)


def test_leading_blank_line() -> None:
    with pytest.raises(MapError, match="줄 1: 첫 줄이 비어 있다"):
        parse_map("\n1..\n")


@pytest.mark.parametrize("char", ["\x0c", "\x0b", "\x1c", "\x85", "\u2028", "\r"])
def test_control_chars_are_not_line_breaks(char: str) -> None:
    """줄은 `\\n`으로만 나눈다. 다른 줄 바꿈 문자는 허용하지 않는 문자다.

    예외는 `\\r\\n` 줄 끝의 `\\r`뿐이다.
    """
    with pytest.raises(MapError, match="줄 1, 열 4") as info:
        parse_map(f"1.E{char}...\n")

    assert "허용하지 않는 문자" in str(info.value)


def test_read_map_rejects_non_utf8(tmp_path: Path) -> None:
    path = tmp_path / "bad.txt"
    path.write_bytes(b"1.\xff\n")

    with pytest.raises(MapError, match="UTF-8"):
        read_map(path)


# T-F02-03 ---------------------------------------------------------------------


def test_missing_seat_marker() -> None:
    """T-F02-03: agents=3인데 시작 표식 2가 없다."""
    parsed = parse_map("1...E\n.....\n....3\n")

    with pytest.raises(MapError, match="시작 표식 2이\\(가\\) 없다") as info:
        validate_map(parsed, agents=3, exit_count=1, resources=0)

    assert "맵의 시작 표식: 1, 3" in str(info.value)
    validate_map(parsed, agents=1, exit_count=1, resources=0)


def test_walled_in_start() -> None:
    """T-F02-03: 벽으로 둘러싸인 시작점."""
    parsed = parse_map("1...E\n.....\n.###.\n.#2#.\n.###.\n")

    with pytest.raises(
        MapError,
        match="좌석 1의 시작점 Position\\(x=0, y=0\\)과 좌석 2의 시작점 Position\\(x=2, y=3\\)",
    ):
        validate_map(parsed, agents=2, exit_count=1, resources=0)


def test_not_enough_exit_candidates(draft: ParsedMap) -> None:
    """T-F02-03: exit_count=5인데 후보는 4개."""
    with pytest.raises(MapError, match="탈출구 5개가 필요하지만 탈출구 후보는 4개"):
        validate_map(draft, agents=3, exit_count=5, resources=20)

    validate_map(draft, agents=3, exit_count=4, resources=20)


def test_not_enough_resource_cells(draft: ParsedMap) -> None:
    """T-F02-03: 자원 후보 칸 부족.

    초안 맵의 후보는 400 − 벽 36 − 시작점 3 − 탈출구 후보 4 = 357칸이다.
    """
    assert len(resource_candidates(draft)) == 357

    validate_map(draft, agents=3, exit_count=1, resources=357)
    with pytest.raises(MapError, match="자원 칸 358개가 필요하지만 후보 칸은 357개"):
        validate_map(draft, agents=3, exit_count=1, resources=358)


def test_unreachable_exit_candidate() -> None:
    parsed = parse_map("1....\n.....\n###..\nE#...\n")

    with pytest.raises(MapError, match="탈출구 후보 Position\\(x=0, y=3\\)"):
        validate_map(parsed, agents=1, exit_count=1, resources=0)


def test_unused_seat_may_be_unreachable() -> None:
    """쓰지 않는 좌석(agents보다 큰 번호)은 연결 검사에서 빠진다."""
    parsed = parse_map("1...E\n.....\n.###.\n.#2#.\n.###.\n")

    validate_map(parsed, agents=1, exit_count=1, resources=0)


# T-F02-04 ---------------------------------------------------------------------


def test_draft_map_fairness(draft: ParsedMap) -> None:
    """T-F02-04: 좌석별 탈출구 후보까지 BFS 거리 평균의 최댓값 − 최솟값 ≤ 2.

    설계 문서의 실측값은 17.5 / 17.0 / 17.0이다.
    """
    means = []
    for start in draft.starts:
        distances = distances_from(draft.grid, start)
        to_exits = [distances[e] for e in draft.exit_candidates]
        means.append(sum(to_exits) / len(to_exits))

    assert means == [17.5, 17.0, 17.0]
    assert max(means) - min(means) <= 2


def test_draft_map_exit_distances_example(draft: ParsedMap) -> None:
    """설계 문서의 예: 탈출구 (19,10)이면 좌석 1·2·3의 거리 25·10·24."""
    exit_cell = Position(19, 10)

    assert [distances_from(draft.grid, s)[exit_cell] for s in draft.starts] == [25, 10, 24]


# 맵 도구 ------------------------------------------------------------------------


def test_distances_from_walls_and_unreachable() -> None:
    parsed = parse_map("1.#.\n..#.\n")
    distances = distances_from(parsed.grid, Position(0, 0))

    assert distances == {
        Position(0, 0): 0,
        Position(1, 0): 1,
        Position(0, 1): 1,
        Position(1, 1): 2,
    }
    with pytest.raises(ValueError, match="벽"):
        distances_from(parsed.grid, Position(2, 0))


def test_resource_candidates_exclude_markers_and_unreachable() -> None:
    """후보 = 좌석 1과 연결된 EMPTY 칸 − 모든 시작 표식(쓰지 않는 좌석 포함) − 모든 탈출구 후보."""
    parsed = parse_map("1.2E\n....\n####\n...3\n")

    assert resource_candidates(parsed) == (
        Position(1, 0),
        Position(0, 1),
        Position(1, 1),
        Position(2, 1),
        Position(3, 1),
    )


def test_parsed_map_rejects_mismatched_seats() -> None:
    grid = parse_map("1.\n").grid
    with pytest.raises(ValueError, match="길이"):
        ParsedMap(grid, starts=(Position(0, 0),), seats=(), exit_candidates=())
    with pytest.raises(ValueError, match="오름차순"):
        ParsedMap(grid, starts=(Position(0, 0), Position(1, 0)), seats=(2, 1), exit_candidates=())


def test_parsed_map_rejects_unsorted_exit_candidates() -> None:
    """월드 생성은 후보를 이 순서대로 섞으므로 순서가 다르면 같은 시드에서 다른 탈출구가 나온다."""
    grid = parse_map("1.\n..\n").grid
    with pytest.raises(ValueError, match="\\(y, x\\) 순"):
        ParsedMap(
            grid,
            starts=(Position(0, 0),),
            seats=(1,),
            exit_candidates=(Position(0, 1), Position(1, 0)),
        )
