"""ASCII 맵 파싱과 검증(F02, DD-16).

맵 파일 문자: `#` WALL, `.` EMPTY, `E` 탈출구 후보, `1`~`9` 시작점(숫자 = 좌석 번호).
맵 크기는 파일에서 정한다. 탈출구 후보와 시작점 칸은 격자에서 EMPTY로 두고 위치만 따로
담는다. 어느 후보를 실제 탈출구로 쓸지는 월드 생성(DD-17)이 정한다.

검증 실패는 재시도하지 않고 `MapError`를 낸다. 맵은 고정이라 같은 입력이면 항상 같은 결과다.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path

from mas_sandbox.core.models import Direction, GridMap, Position, TileType, yx_key

_TILE_CHARS = {"#": TileType.WALL, ".": TileType.EMPTY}
_EXIT_CHAR = "E"
_SEAT_CHARS = "123456789"
_ALLOWED = "'#', '.', 'E', '1'~'9'"


class MapError(ValueError):
    """맵 파싱·검증 오류. 파싱 오류는 1부터 센 `line`·`column`을 담는다."""

    def __init__(self, message: str, *, line: int | None = None, column: int | None = None):
        self.line = line
        self.column = column
        if line is not None and column is not None:
            where = f"줄 {line}, 열 {column} (x={column - 1}, y={line - 1}): "
        elif line is not None:
            where = f"줄 {line}: "
        else:
            where = ""
        super().__init__(where + message)


@dataclass(frozen=True)
class ParsedMap:
    """파싱한 맵. `starts[i]`는 좌석 `seats[i]`의 시작점이고 좌석 번호 오름차순이다.

    좌석 번호가 1부터 빠짐없이 이어지는지는 `validate_map()`이 Agent 수와 함께 확인한다.
    """

    grid: GridMap
    starts: tuple[Position, ...]
    seats: tuple[int, ...]
    exit_candidates: tuple[Position, ...]

    def __post_init__(self) -> None:
        if len(self.starts) != len(self.seats):
            raise ValueError("starts와 seats의 길이가 다르다")
        if list(self.seats) != sorted(set(self.seats)):
            raise ValueError(f"seats는 중복 없는 오름차순이어야 한다: {self.seats}")
        # 월드 생성이 이 순서 그대로 섞으므로 순서가 다르면 같은 시드에서 다른 탈출구가 나온다.
        if list(self.exit_candidates) != sorted(set(self.exit_candidates), key=yx_key):
            raise ValueError(
                f"exit_candidates는 중복 없는 (y, x) 순이어야 한다: {self.exit_candidates}"
            )

    def start_of(self, seat: int) -> Position:
        """좌석 `seat`의 시작점. 없으면 `KeyError`."""
        for s, position in zip(self.seats, self.starts, strict=True):
            if s == seat:
                return position
        raise KeyError(seat)


def parse_map(text: str) -> ParsedMap:
    """맵 텍스트를 파싱한다. 줄 끝 문자는 `\\n`·`\\r\\n` 모두 되고, 끝의 빈 줄은 무시한다.

    줄은 `\\n`으로만 나눈다. `str.splitlines()`는 `\\f`·`\\v` 같은 제어 문자에서도 줄을 나눠
    허용하지 않는 문자를 조용히 통과시키기 때문이다.
    """
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        raise MapError("맵이 비어 있다")
    if lines[0] == "":
        raise MapError("첫 줄이 비어 있다", line=1)

    width = len(lines[0])
    rows: list[tuple[TileType, ...]] = []
    seat_at: dict[int, tuple[Position, int, int]] = {}
    exit_candidates: list[Position] = []
    for y, line in enumerate(lines):
        line_no = y + 1
        if len(line) != width:
            raise MapError(f"줄 길이 {len(line)}이 첫 줄 길이 {width}와 다르다", line=line_no)
        row: list[TileType] = []
        for x, char in enumerate(line):
            column = x + 1
            position = Position(x, y)
            if char in _TILE_CHARS:
                row.append(_TILE_CHARS[char])
                continue
            if char == _EXIT_CHAR:
                exit_candidates.append(position)
            elif char in _SEAT_CHARS:
                seat = int(char)
                if seat in seat_at:
                    _, first_line, first_column = seat_at[seat]
                    raise MapError(
                        f"시작 표식 {seat}가 중복된다 (처음: 줄 {first_line}, 열 {first_column})",
                        line=line_no,
                        column=column,
                    )
                seat_at[seat] = (position, line_no, column)
            else:
                raise MapError(
                    f"허용하지 않는 문자 {char!r} (허용: {_ALLOWED})", line=line_no, column=column
                )
            row.append(TileType.EMPTY)
        rows.append(tuple(row))

    seats = tuple(sorted(seat_at))
    return ParsedMap(
        grid=GridMap(width=width, height=len(rows), tiles=tuple(rows)),
        starts=tuple(seat_at[s][0] for s in seats),
        seats=seats,
        exit_candidates=tuple(sorted(exit_candidates, key=yx_key)),
    )


def parse_map_bytes(data: bytes) -> ParsedMap:
    """맵 파일 내용을 UTF-8(BOM 허용)로 풀어 `parse_map()`한다. UTF-8이 아니면 `MapError`."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as err:
        raise MapError(f"UTF-8로 읽을 수 없다: {err}") from err
    return parse_map(text)


def read_map(path: Path) -> ParsedMap:
    """파일을 읽어 `parse_map_bytes()`한다."""
    return parse_map_bytes(path.read_bytes())


def distances_from(grid: GridMap, start: Position) -> dict[Position, int]:
    """`start`에서 WALL이 아닌 칸을 4방향으로 밟아 갈 때의 BFS 거리.

    도달할 수 없는 칸은 결과에 없다. 이웃은 DD-01 순서(N, E, S, W)로 넓힌다.
    """
    if grid.tile_at(start) is TileType.WALL:
        raise ValueError(f"{start}는 벽이다")
    distances = {start: 0}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for direction in Direction:
            nxt = current.moved(direction)
            if nxt in distances or not grid.in_bounds(nxt):
                continue
            if grid.tile_at(nxt) is TileType.WALL:
                continue
            distances[nxt] = distances[current] + 1
            queue.append(nxt)
    return distances


def resource_candidates(parsed: ParsedMap) -> tuple[Position, ...]:
    """자원을 놓을 수 있는 칸을 `(y, x)` 순으로.

    좌석 1 시작점과 같은 4방향 연결 영역의 EMPTY 칸 중 모든 시작 표식과 모든 탈출구 후보를
    뺀 칸이다. 쓰지 않는 좌석의 시작점도 빼므로 Agent 수가 바뀌어도 후보는 같다.
    """
    if 1 not in parsed.seats:
        raise MapError("시작 표식 1이 없다")
    region = distances_from(parsed.grid, parsed.start_of(1))
    reserved = set(parsed.starts) | set(parsed.exit_candidates)
    cells = [p for p in region if p not in reserved and parsed.grid.tile_at(p) is TileType.EMPTY]
    return tuple(sorted(cells, key=yx_key))


def validate_map(parsed: ParsedMap, agents: int, exit_count: int, resources: int) -> None:
    """월드를 만들 수 있는 맵인지 확인한다. 실패하면 원인을 담은 `MapError`.

    - 시작 표식 `1..agents`가 모두 있다.
    - 탈출구 후보가 `exit_count`개 이상이다.
    - 쓰는 시작점 `1..agents`와 모든 탈출구 후보가 하나의 4방향 연결 영역에 있다.
    - 자원 후보 칸(`resource_candidates()`)이 `resources`개 이상이다.
    """
    if agents < 1:
        raise MapError(f"Agent 수는 1 이상이어야 한다: {agents}")
    missing = [seat for seat in range(1, agents + 1) if seat not in parsed.seats]
    if missing:
        found = ", ".join(map(str, parsed.seats)) or "없음"
        raise MapError(
            f"시작 표식 {', '.join(map(str, missing))}이(가) 없다 "
            f"(Agent {agents}명, 맵의 시작 표식: {found})"
        )
    if exit_count < 1:
        raise MapError(f"탈출구 수는 1 이상이어야 한다: {exit_count}")
    if len(parsed.exit_candidates) < exit_count:
        raise MapError(
            f"탈출구 {exit_count}개가 필요하지만 탈출구 후보는 {len(parsed.exit_candidates)}개다"
        )

    first = parsed.start_of(1)
    region = distances_from(parsed.grid, first)
    for seat in range(2, agents + 1):
        start = parsed.start_of(seat)
        if start not in region:
            raise MapError(
                f"좌석 1의 시작점 {first}과 좌석 {seat}의 시작점 {start}이 이어져 있지 않다"
            )
    for candidate in parsed.exit_candidates:
        if candidate not in region:
            raise MapError(f"좌석 1의 시작점 {first}과 탈출구 후보 {candidate}가 이어져 있지 않다")

    if resources < 0:
        raise MapError(f"자원 칸 수는 0 이상이어야 한다: {resources}")
    available = len(resource_candidates(parsed))
    if available < resources:
        raise MapError(f"자원 칸 {resources}개가 필요하지만 후보 칸은 {available}개다")
