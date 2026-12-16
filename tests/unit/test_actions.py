"""F03 행동 모델 인수 테스트 (T-F03-01)와 `precondition_failure` 판정 순서·읽는 범위 검사.

월드 상태로 하는 정적 실패 판정(T-F03-02)은 `test_resolver.py`에 있다.
"""

import json
from collections.abc import Mapping

import pytest

from mas_sandbox.core.actions import (
    CANDIDATE_ACTIONS,
    Action,
    ActionParseError,
    ActionType,
    LocalView,
    Outcome,
    precondition_failure,
)
from mas_sandbox.core.models import Direction, Position, Resource, TileType

# T-F03-01 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        {"type": "MOVE", "direction": "E"},
        {"type": "MOVE", "direction": "N"},
        {"type": "COLLECT"},
        {"type": "WAIT"},
        {"type": "EXTRACT"},
    ],
)
def test_action_round_trip(data: dict[str, str]) -> None:
    """T-F03-01: `from_dict` → `to_dict`가 원래 dict와 같다."""
    action = Action.from_dict(data)

    assert action.to_dict() == data
    assert Action.from_dict(action.to_dict()) == action


def test_all_candidates_round_trip_through_json() -> None:
    """T-F03-01: 후보 7개 모두 `to_dict` → JSON 문자열 → `from_dict` 왕복이 같은 행동이다."""
    for action in CANDIDATE_ACTIONS:
        assert Action.from_dict(json.loads(json.dumps(action.to_dict()))) == action


def test_move_east_parses_to_direction() -> None:
    """T-F03-01: `{"type":"MOVE","direction":"E"}`는 `Action.move(Direction.E)`다."""
    assert Action.from_dict({"type": "MOVE", "direction": "E"}) == Action.move(Direction.E)


@pytest.mark.parametrize(
    "data",
    [
        {"type": "MOVE"},  # 방향 누락
        {"type": "JUMP"},  # 알 수 없는 타입
        {"type": "WAIT", "direction": "N"},  # MOVE가 아닌데 방향
        {"type": "WAIT", "extra": 1},  # 알 수 없는 키
        {"type": "MOVE", "direction": "E", "reason": "가까움"},  # 키 추가
        {},  # type 누락
        {"direction": "E"},  # type 누락
        {"type": "move", "direction": "E"},  # 대소문자 구분
        {"type": "MOVE", "direction": "NE"},  # 알 수 없는 방향
        {"type": "MOVE", "direction": "e"},
        {"type": "MOVE", "direction": None},
        {"type": "MOVE", "direction": 1},
        {"type": "MOVE", "direction": [0, -1]},  # Direction 값(tuple)으로 쓴 방향
        {"type": "WAIT", "direction": None},  # null 방향도 키가 있으면 거절
        {"type": None},
        {"type": 1},
        {"type": ["MOVE"]},
    ],
)
def test_action_parse_rejects_malformed(data: dict[str, object]) -> None:
    """T-F03-01: 잘못된 형식은 모두 `ActionParseError`다."""
    with pytest.raises(ActionParseError):
        Action.from_dict(data)


@pytest.mark.parametrize("data", [None, "MOVE", ["MOVE", "E"], 3, {1: "MOVE"}])
def test_action_parse_rejects_non_mapping_or_non_str_key(data: object) -> None:
    """LLM 응답처럼 매핑이 아닌 값이나 str이 아닌 키도 `ActionParseError`다."""
    with pytest.raises(ActionParseError):
        Action.from_dict(data)  # type: ignore[arg-type]


def test_action_parse_error_message_is_bounded() -> None:
    """긴 값(예: LLM이 낸 긴 문자열)이 와도 오류 메시지가 짧게 줄어든다."""
    with pytest.raises(ActionParseError) as excinfo:
        Action.from_dict({"type": "X" * 100_000})

    assert len(str(excinfo.value)) < 200


def test_action_parse_error_is_value_error() -> None:
    """호출자가 `ValueError`로도 잡을 수 있다."""
    assert issubclass(ActionParseError, ValueError)


def test_action_constructor_validation() -> None:
    """T-F03-01: `Action(MOVE, None)`은 `ValueError`, MOVE가 아닌데 방향을 주면 `ValueError`."""
    with pytest.raises(ValueError):
        Action(ActionType.MOVE, None)
    with pytest.raises(ValueError):
        Action(ActionType.MOVE)
    for action_type in (ActionType.COLLECT, ActionType.WAIT, ActionType.EXTRACT):
        with pytest.raises(ValueError):
            Action(action_type, Direction.N)


def test_action_constructor_rejects_wrong_types() -> None:
    with pytest.raises(TypeError):
        Action("MOVE", Direction.E)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Action(ActionType.MOVE, "E")  # type: ignore[arg-type]


def test_action_factories_and_hash() -> None:
    """팩토리가 맞는 행동을 만들고, 같은 행동은 같고 해시도 같다(legal_actions 비교용)."""
    assert Action.move(Direction.S) == Action(ActionType.MOVE, Direction.S)
    assert Action.collect() == Action(ActionType.COLLECT)
    assert Action.wait() == Action(ActionType.WAIT)
    assert Action.extract() == Action(ActionType.EXTRACT)
    assert len({Action.wait(), Action.wait(), Action.move(Direction.N)}) == 2


def test_candidate_actions_order() -> None:
    """후보 7개가 DD-09 순서(MOVE N, E, S, W, COLLECT, EXTRACT, WAIT)다."""
    assert [a.to_dict() for a in CANDIDATE_ACTIONS] == [
        {"type": "MOVE", "direction": "N"},
        {"type": "MOVE", "direction": "E"},
        {"type": "MOVE", "direction": "S"},
        {"type": "MOVE", "direction": "W"},
        {"type": "COLLECT"},
        {"type": "EXTRACT"},
        {"type": "WAIT"},
    ]


# precondition_failure: 판정 순서와 읽는 칸 ------------------------------------------


class StubView:
    """테스트용 `LocalView`. 읽은 칸을 기록하고, 주어진 칸 밖을 읽으면 `KeyError`를 낸다."""

    def __init__(
        self,
        position: Position,
        tiles: Mapping[Position, TileType],
        *,
        energy: int = 50,
        resources: Mapping[Position, Resource] | None = None,
        occupied: frozenset[Position] = frozenset(),
        size: int = 5,
    ) -> None:
        self._position = position
        self._tiles = dict(tiles)
        self._energy = energy
        self._resources = dict(resources or {})
        self._occupied = occupied
        self._size = size
        self.read: set[Position] = set()

    def self_position(self) -> Position:
        return self._position

    def self_energy(self) -> int:
        return self._energy

    def max_energy(self) -> int:
        return 100

    def in_bounds(self, p: Position) -> bool:
        return 0 <= p.x < self._size and 0 <= p.y < self._size

    def tile_at(self, p: Position) -> TileType:
        self.read.add(p)
        return self._tiles[p]

    def resource_at(self, p: Position) -> Resource | None:
        self.read.add(p)
        return self._resources.get(p)

    def is_occupied(self, p: Position) -> bool:
        self.read.add(p)
        return p in self._occupied


def cross(center: Position, tile: TileType = TileType.EMPTY) -> dict[Position, TileType]:
    """`center`와 4방향 인접 칸만 담은 타일 사전(시야 반경 1과 같은 범위)."""
    return {center: tile} | {center.moved(d): TileType.EMPTY for d in Direction}


def test_stub_view_satisfies_local_view() -> None:
    view: LocalView = StubView(Position(2, 2), cross(Position(2, 2)))
    assert precondition_failure(view, Action.wait()) is None


def test_precondition_reads_only_current_and_adjacent_cells() -> None:
    """DD-09: 판정은 현재 칸과 인접 칸만 읽으므로 시야 반경 1인 관측 뷰로도 된다."""
    here = Position(2, 2)
    allowed = set(cross(here))
    for action in CANDIDATE_ACTIONS:
        view = StubView(here, cross(here, TileType.EXIT))
        precondition_failure(view, action)
        assert view.read <= allowed, action


def test_move_out_of_bounds_does_not_read_tile() -> None:
    """맵 밖 목적지는 `tile_at`을 부르기 전에 `OUT_OF_BOUNDS`로 끝난다(맵 밖은 읽을 수 없다)."""
    here = Position(0, 0)
    view = StubView(here, {here: TileType.EMPTY})

    assert precondition_failure(view, Action.move(Direction.N)) is Outcome.OUT_OF_BOUNDS
    assert precondition_failure(view, Action.move(Direction.W)) is Outcome.OUT_OF_BOUNDS
    assert view.read == set()


def test_wall_checked_before_occupancy() -> None:
    """MOVE 판정 순서: BLOCKED_WALL이 BLOCKED_OCCUPIED보다 먼저다."""
    here = Position(2, 2)
    target = here.moved(Direction.E)
    tiles = cross(here) | {target: TileType.WALL}
    view = StubView(here, tiles, occupied=frozenset({target}))

    assert precondition_failure(view, Action.move(Direction.E)) is Outcome.BLOCKED_WALL


def test_no_resource_checked_before_supply_full() -> None:
    """COLLECT 판정 순서: 자원이 없으면 에너지가 가득 차도 NO_RESOURCE다."""
    here = Position(2, 2)
    view = StubView(here, cross(here), energy=100)

    assert precondition_failure(view, Action.collect()) is Outcome.NO_RESOURCE
