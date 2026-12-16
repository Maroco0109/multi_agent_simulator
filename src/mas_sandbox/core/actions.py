"""행동, 결과 분류, 전제조건 판정(F03). 결과 분류는 DD-06, legal_actions 공유는 DD-09를 따른다.

- `Action.from_dict()`는 Phase 5 LLM 응답 파싱에도 다시 쓰이므로 알 수 없는 키·타입·방향을
  모두 `ActionParseError`로 거절한다. 대소문자도 구분한다(`"move"`는 오류).
- `precondition_failure()`는 엔진(`resolver.WorldView`)과 관측(F04, `legal_actions()`)이 같이
  쓰는 유일한 정적 판정 함수다. 엔진 쪽에만 조건을 더하면 "legal_actions 안의 행동은 SUCCESS 또는
  COLLISION_LOST로만 끝난다"는 DD-09의 보장이 깨지므로, 조건은 반드시 이 함수에 넣는다.
"""

from __future__ import annotations

import reprlib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, final

from mas_sandbox.core.models import Direction, Position, Resource, ResourceType, TileType


class ActionType(Enum):
    MOVE = "MOVE"
    COLLECT = "COLLECT"
    WAIT = "WAIT"
    EXTRACT = "EXTRACT"


class ActionParseError(ValueError):
    """`Action.from_dict()`가 받은 값이 행동 형식에 맞지 않는다."""


_TYPES_BY_NAME = {t.name: t for t in ActionType}
_DIRECTIONS_BY_NAME = {d.name: d for d in Direction}
_ALLOWED_KEYS = frozenset({"type", "direction"})


def _short(value: object) -> str:
    """오류 메시지용 repr. 긴 LLM 응답이 메시지·기록을 부풀리지 않게 길이를 줄인다."""
    return reprlib.repr(value)


@final
@dataclass(frozen=True)
class Action:
    """Agent가 한 Tick에 내는 행동. MOVE만 direction을 가진다.

    `@final`: 하위 클래스 인스턴스는 같은 행동이어도 `==`가 False가 되어(dataclass `__eq__`는
    클래스까지 비교) legal_actions 비교와 기록이 어긋난다.
    """

    type: ActionType
    direction: Direction | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.type, ActionType):
            raise TypeError(f"type은 ActionType이어야 한다: {self.type!r}")
        if self.direction is not None and not isinstance(self.direction, Direction):
            raise TypeError(f"direction은 Direction 또는 None이어야 한다: {self.direction!r}")
        if self.type is ActionType.MOVE and self.direction is None:
            raise ValueError("MOVE에는 direction이 필요하다")
        if self.type is not ActionType.MOVE and self.direction is not None:
            raise ValueError(f"{self.type.name}에는 direction을 줄 수 없다")

    @classmethod
    def move(cls, direction: Direction) -> Action:
        return cls(ActionType.MOVE, direction)

    @classmethod
    def collect(cls) -> Action:
        return cls(ActionType.COLLECT)

    @classmethod
    def wait(cls) -> Action:
        return cls(ActionType.WAIT)

    @classmethod
    def extract(cls) -> Action:
        return cls(ActionType.EXTRACT)

    def to_dict(self) -> dict[str, str]:
        """`{"type": "MOVE", "direction": "E"}` 또는 `{"type": "WAIT"}`. Enum은 이름(DD-13)."""
        data = {"type": self.type.name}
        if self.direction is not None:
            data["direction"] = self.direction.name
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Action:
        """`to_dict()`의 역. 형식이 조금이라도 다르면 `ActionParseError`."""
        if not isinstance(data, Mapping):
            raise ActionParseError(f"행동은 객체(매핑)여야 한다: {type(data).__name__}")
        for key in data:
            if not isinstance(key, str) or key not in _ALLOWED_KEYS:
                raise ActionParseError(f"알 수 없는 키: {_short(key)} (허용: type, direction)")
        if "type" not in data:
            raise ActionParseError("type 키가 없다")
        type_name = data["type"]
        if not isinstance(type_name, str) or type_name not in _TYPES_BY_NAME:
            raise ActionParseError(
                f"알 수 없는 행동 타입: {_short(type_name)} (허용: {', '.join(_TYPES_BY_NAME)})"
            )
        action_type = _TYPES_BY_NAME[type_name]
        if action_type is not ActionType.MOVE:
            if "direction" in data:
                raise ActionParseError(f"{type_name}에는 direction을 줄 수 없다")
            return cls(action_type)
        if "direction" not in data:
            raise ActionParseError("MOVE에는 direction이 필요하다")
        direction_name = data["direction"]
        if not isinstance(direction_name, str) or direction_name not in _DIRECTIONS_BY_NAME:
            raise ActionParseError(f"알 수 없는 방향: {_short(direction_name)} (허용: N, E, S, W)")
        return cls(action_type, _DIRECTIONS_BY_NAME[direction_name])


CANDIDATE_ACTIONS: tuple[Action, ...] = (
    *(Action.move(d) for d in Direction),
    Action.collect(),
    Action.extract(),
    Action.wait(),
)
"""가능한 행동 7개를 legal_actions 순서(DD-09: MOVE N, E, S, W, COLLECT, EXTRACT, WAIT)로."""


class Outcome(Enum):
    """행동 결과(DD-06). SUCCESS 말고는 모두 실패이고, 실패한 행동은 WAIT으로 적용된다."""

    SUCCESS = "SUCCESS"
    OUT_OF_BOUNDS = "OUT_OF_BOUNDS"
    BLOCKED_WALL = "BLOCKED_WALL"
    BLOCKED_OCCUPIED = "BLOCKED_OCCUPIED"
    COLLISION_LOST = "COLLISION_LOST"
    NO_RESOURCE = "NO_RESOURCE"
    SUPPLY_FULL = "SUPPLY_FULL"
    NOT_ON_EXIT = "NOT_ON_EXIT"


class LocalView(Protocol):
    """한 Agent 입장에서 본 Tick 시작 스냅샷. 엔진은 월드 뷰로, 관측(F04)은 관측 뷰로 구현한다."""

    def self_position(self) -> Position: ...

    def self_energy(self) -> int: ...

    def max_energy(self) -> int: ...

    def in_bounds(self, p: Position) -> bool: ...

    def tile_at(self, p: Position) -> TileType:
        """`p`의 타일. 관측 뷰는 보이지 않는 칸이면 `KeyError`를 낸다.

        맵 밖 `p`로는 부르지 않는다(호출자가 `in_bounds()`를 먼저 본다). 맵 밖에서의 동작은
        구현마다 다를 수 있다(`WorldView`는 `IndexError`).
        """
        ...

    def resource_at(self, p: Position) -> Resource | None: ...

    def is_occupied(self, p: Position) -> bool:
        """Tick 시작 시 자기 말고 다른 ACTIVE Agent가 `p`에 있는가(DD-04)."""
        ...


def precondition_failure(view: LocalView, action: Action) -> Outcome | None:
    """정적 전제조건을 어기면 그 Outcome, 통과하면 `None`. 충돌(COLLISION_LOST)은 보지 않는다.

    판정 순서: MOVE `OUT_OF_BOUNDS → BLOCKED_WALL → BLOCKED_OCCUPIED`, COLLECT
    `NO_RESOURCE → SUPPLY_FULL`, EXTRACT `NOT_ON_EXIT`, WAIT 항상 통과. 뷰에서는 현재 칸과
    인접 칸만 읽으므로 `vision_radius >= 1`인 관측 뷰로도 판정할 수 있다(DD-09).
    """
    here = view.self_position()
    match action.type:
        case ActionType.MOVE:
            assert action.direction is not None  # Action 생성자가 보장한다.
            target = here.moved(action.direction)
            if not view.in_bounds(target):
                return Outcome.OUT_OF_BOUNDS
            if view.tile_at(target) is TileType.WALL:
                return Outcome.BLOCKED_WALL
            if view.is_occupied(target):
                return Outcome.BLOCKED_OCCUPIED
            return None
        case ActionType.COLLECT:
            resource = view.resource_at(here)
            if resource is None:
                return Outcome.NO_RESOURCE
            if resource.type is ResourceType.SUPPLY and view.self_energy() >= view.max_energy():
                return Outcome.SUPPLY_FULL
            return None
        case ActionType.EXTRACT:
            if view.tile_at(here) is not TileType.EXIT:
                return Outcome.NOT_ON_EXIT
            return None
        case ActionType.WAIT:
            return None


def legal_actions(view: LocalView) -> tuple[Action, ...]:
    """`CANDIDATE_ACTIONS` 중 `precondition_failure()`를 통과하는 행동을 같은 순서로(DD-09).

    관측(F04)은 관측 뷰로 이 함수를 불러 `Observation.legal_actions`를 만든다. 후보와 판정과
    순서를 한 모듈에 두어, 후보를 바꿀 때 legal_actions가 따로 놀지 않게 한다.
    """
    return tuple(
        action for action in CANDIDATE_ACTIONS if precondition_failure(view, action) is None
    )
