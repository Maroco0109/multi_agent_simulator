"""불변 도메인 모델(F01). 좌표·방향은 DD-01, 순회 순서는 DD-14를 따른다.

- 좌표는 `(x, y)`이고 좌상단이 `(0, 0)`, y는 아래로 증가한다.
- Agent는 agent_id 순, 칸과 자원은 `(y, x)` 순으로 담는다. 결과에 영향을 주는 컬렉션을
  `set` 순회 순서에 맡기지 않기 위해서다(문자열·Enum 해시는 `PYTHONHASHSEED`마다 다르다).
- `AgentState`에는 policy_id가 없다(DD-18). agent_id → policy_id 매핑은 Runner가 가진다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import NamedTuple

from mas_sandbox.core.rng import SEED_LIMIT


class Direction(Enum):
    """이동 방향. 정의 순서 `N, E, S, W`가 legal_actions·BFS 확장 순서다(DD-01)."""

    N = (0, -1)
    E = (1, 0)
    S = (0, 1)
    W = (-1, 0)

    @property
    def dx(self) -> int:
        return self.value[0]

    @property
    def dy(self) -> int:
        return self.value[1]


class TileType(Enum):
    EMPTY = "EMPTY"
    WALL = "WALL"
    EXIT = "EXIT"


class ResourceType(Enum):
    SUPPLY = "SUPPLY"
    LOOT = "LOOT"


class AgentStatus(Enum):
    ACTIVE = "ACTIVE"
    EXTRACTED = "EXTRACTED"
    EXHAUSTED = "EXHAUSTED"
    TIMED_OUT = "TIMED_OUT"


class Position(NamedTuple):
    x: int
    y: int

    def moved(self, direction: Direction) -> Position:
        """`direction`으로 한 칸 옮긴 좌표. 맵 경계는 확인하지 않는다."""
        return Position(self.x + direction.dx, self.y + direction.dy)


def yx_key(position: Position) -> tuple[int, int]:
    """칸 정렬 키 `(y, x)`(DD-14). `Position`은 tuple이라 그냥 `sorted()`하면 `(x, y)` 순이 된다."""
    return (position.y, position.x)


@dataclass(frozen=True)
class Resource:
    type: ResourceType
    amount: int


@dataclass(frozen=True)
class AgentState:
    agent_id: str
    position: Position
    energy: int
    inventory: int
    status: AgentStatus


@dataclass(frozen=True)
class GridMap:
    """정적 타일 격자. `tiles[y][x]`로 읽는다."""

    width: int
    height: int
    tiles: tuple[tuple[TileType, ...], ...]

    def __post_init__(self) -> None:
        # list가 들어와도 나중에 바깥에서 바꿀 수 없도록 tuple로 복사해 둔다.
        tiles = tuple(tuple(row) for row in self.tiles)
        if self.width < 1 or self.height < 1:
            raise ValueError(f"격자 크기는 1 이상이어야 한다: {self.width}x{self.height}")
        if len(tiles) != self.height or any(len(row) != self.width for row in tiles):
            raise ValueError(f"tiles 모양이 {self.width}x{self.height}와 다르다")
        for row in tiles:
            for tile in row:
                if not isinstance(tile, TileType):
                    raise TypeError(f"tiles에는 TileType만 올 수 있다: {tile!r}")
        object.__setattr__(self, "tiles", tiles)

    def in_bounds(self, p: Position) -> bool:
        return 0 <= p.x < self.width and 0 <= p.y < self.height

    def tile_at(self, p: Position) -> TileType:
        """`p`의 타일. 맵 밖이면 `IndexError`(음수 인덱스가 반대편 칸을 읽지 않게)."""
        if not self.in_bounds(p):
            raise IndexError(f"{p}는 {self.width}x{self.height} 격자 밖이다")
        return self.tiles[p.y][p.x]


@dataclass(frozen=True)
class Rules:
    """에피소드 규칙 상수. 값 범위 검증은 시나리오 설정(F02, DD-19)이 맡는다.

    LOOT 수집은 항상 inventory +1이라 필드가 없다(DD-03).
    """

    max_ticks: int
    initial_energy: int
    max_energy: int
    energy_per_tick: int
    supply_gain: int
    vision_radius: int


@dataclass(frozen=True)
class WorldSpec:
    """에피소드 동안 변하지 않는 것. 정책에 직접 넘기지 않는다."""

    grid: GridMap
    rules: Rules
    agent_ids: tuple[str, ...]
    collision_seed: int

    def __post_init__(self) -> None:
        # 문자열 하나가 들어오면 글자 단위 id가 되므로 str 자체를 먼저 막는다.
        if isinstance(self.agent_ids, str) or not all(isinstance(i, str) for i in self.agent_ids):
            raise TypeError(f"agent_ids는 str의 tuple이어야 한다: {self.agent_ids!r}")
        agent_ids = tuple(sorted(self.agent_ids))
        if len(set(agent_ids)) != len(agent_ids):
            raise ValueError(f"agent_id가 중복된다: {agent_ids}")
        seed = self.collision_seed
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < SEED_LIMIT:
            raise ValueError(f"collision_seed는 0 이상 2^63 미만의 int여야 한다: {seed!r}")
        object.__setattr__(self, "agent_ids", agent_ids)


@dataclass(frozen=True)
class WorldState:
    """Tick이 끝날 때마다 새로 만드는 동적 상태. `tick`은 끝난 Tick 수다(DD-02).

    생성할 때 입력을 복사해 Agent를 agent_id 순 tuple로, 자원을 `(y, x)` 순 읽기 전용
    매핑으로 바꾼다. 그래서 넘긴 list·dict를 나중에 바꿔도 상태는 그대로이고, 입력 순서가
    달라도 같은 상태가 된다. 수량이 1 미만인 자원은 받지 않는다(다 쓴 스택은 제거, DD-15).
    `resources`가 읽기 전용 매핑이라 `hash()`와 `dataclasses.asdict()`는 쓸 수 없다. 기록에는
    `canonical.state_to_canonical()`을 쓴다. pickle과 `copy.deepcopy()`는 된다.
    """

    tick: int
    agents: tuple[AgentState, ...]
    resources: Mapping[Position, Resource]

    def __post_init__(self) -> None:
        if self.tick < 0:
            raise ValueError(f"tick은 0 이상이어야 한다: {self.tick}")
        agents = tuple(sorted(self.agents, key=lambda a: a.agent_id))
        ids = [a.agent_id for a in agents]
        if len(set(ids)) != len(ids):
            raise ValueError(f"agent_id가 중복된다: {ids}")
        resources = dict(sorted(self.resources.items(), key=lambda item: yx_key(item[0])))
        for position, resource in resources.items():
            if resource.amount < 1:
                raise ValueError(f"{position}의 자원 수량은 1 이상이어야 한다: {resource.amount}")
        object.__setattr__(self, "agents", agents)
        object.__setattr__(self, "resources", MappingProxyType(resources))

    def __reduce__(self) -> tuple[Callable[..., WorldState], tuple[object, ...]]:
        # MappingProxyType은 pickle·deepcopy가 안 되므로 dict로 풀어서 다시 만든다.
        return (type(self), (self.tick, self.agents, dict(self.resources)))

    @classmethod
    def create(
        cls,
        tick: int,
        agents: Iterable[AgentState],
        resources: Mapping[Position, Resource],
    ) -> WorldState:
        return cls(tick=tick, agents=tuple(agents), resources=resources)

    def agent(self, agent_id: str) -> AgentState:
        for agent in self.agents:
            if agent.agent_id == agent_id:
                return agent
        raise KeyError(agent_id)

    def active_ids(self) -> tuple[str, ...]:
        """ACTIVE Agent의 id를 agent_id 순으로."""
        return tuple(a.agent_id for a in self.agents if a.status is AgentStatus.ACTIVE)
