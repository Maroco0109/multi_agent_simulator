"""관측과 정보 격리(F04, PLAN §5.7, DD-02·04·09·10).

관측은 `(WorldSpec, WorldState, agent_id, PublicRules)`의 순수 함수다. 정책이 받는 정보는 이
모듈의 dataclass 필드가 전부이고, 필드마다 `to_dict()` 키가 하나씩 대응한다. 숨은 정보가 새는
길을 막는 방법은 "넣지 않는 것"뿐이므로 새 필드를 더할 때는 DD-10과 F04 인수 테스트(T-F04-04)의
허용 목록을 같이 고친다.

- 시야: `|dx| + |dy| <= vision_radius`이고 맵 안인 칸. 차폐는 없다(벽 너머도 보인다).
- 다른 Agent는 시야 안의 ACTIVE Agent의 id와 위치만 보인다(비활성 Agent는 DD-04로 빠진다).
- 모든 목록은 `(y, x)` 순 tuple이고, 모든 객체는 frozen dataclass다. 두 Agent의 관측이 공유하는
  객체는 불변 객체(`PublicRules`, `Action`, `Position`, Enum)뿐이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

from mas_sandbox.core.actions import Action, legal_actions
from mas_sandbox.core.models import (
    AgentStatus,
    Position,
    Resource,
    ResourceType,
    TileType,
    WorldSpec,
    WorldState,
    yx_key,
)


def _xy(p: Position) -> list[int]:
    return [p.x, p.y]


@dataclass(frozen=True)
class SelfView:
    agent_id: str
    position: Position
    energy: int
    inventory: int


@dataclass(frozen=True)
class TileView:
    position: Position
    tile: TileType


@dataclass(frozen=True)
class ResourceView:
    position: Position
    type: ResourceType
    amount: int


@dataclass(frozen=True)
class AgentView:
    """다른 Agent에 대해 공개되는 정보. 에너지·인벤토리·상태·정책은 넣지 않는다(PLAN §5.7)."""

    agent_id: str
    position: Position


@dataclass(frozen=True)
class PublicRules:
    """모든 Agent가 처음부터 아는 규칙(DD-10). 자원 총량, 탈출구 수·위치, 시드는 넣지 않는다."""

    width: int
    height: int
    max_ticks: int
    max_energy: int
    energy_per_tick: int
    supply_gain: int
    vision_radius: int
    n_agents: int
    score_loot: int
    score_extraction: int

    def to_dict(self) -> dict[str, int]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def public_rules_from(spec: WorldSpec, score_loot: int, score_extraction: int) -> PublicRules:
    """`spec`과 시나리오의 점수 가중치로 `PublicRules`를 만든다.

    코어는 시나리오 설정을 모르므로 점수 가중치는 정수로 받는다. Runner(F07)가
    `ScenarioConfig.score`로 에피소드마다 한 번 부른다.
    """
    rules = spec.rules
    return PublicRules(
        width=spec.grid.width,
        height=spec.grid.height,
        max_ticks=rules.max_ticks,
        max_energy=rules.max_energy,
        energy_per_tick=rules.energy_per_tick,
        supply_gain=rules.supply_gain,
        vision_radius=rules.vision_radius,
        n_agents=len(spec.agent_ids),
        score_loot=score_loot,
        score_extraction=score_extraction,
    )


@dataclass(frozen=True)
class Observation:
    """한 Agent가 Tick `tick`에 결정할 때 받는 정보. `LocalView`를 구현한다(DD-09).

    `tick`은 지금 결정하는 Tick 번호로, 관측을 만든 상태의 `tick + 1`이다(DD-02).
    생성할 때 목록을 tuple로 복사하고 `(y, x)` 순으로 정렬한다. 손으로 만든 관측(정책 테스트 등)도
    `build_observation()`이 만든 것과 같은 순서가 된다.

    `legal_actions`는 생성자 인자가 아니다. 생성할 때 이 관측 자신을 `LocalView`로 써서
    `actions.legal_actions(self)`로 계산한다. 그래서 legal_actions는 관측에 담긴 정보만으로 정해지고
    (PLAN §5.7), 손으로 만든 관측도 자기 칸 정보와 어긋난 legal_actions를 가질 수 없다. 대신 현재
    칸과 인접 칸 중 맵 안인 칸은 모두 `visible_tiles`에 있어야 한다(없으면 `KeyError`, DD-09).

    `LocalView` 메서드는 보이는 칸만 답한다. 보이지 않는 칸을 물으면 `tile_at`·`resource_at`·
    `is_occupied` 모두 `KeyError`다("없음"과 "모름"을 섞지 않는다). `in_bounds`는 공개된 맵 크기로
    답하므로 어느 칸이든 물을 수 있다.
    """

    tick: int
    self_state: SelfView
    visible_tiles: tuple[TileView, ...]
    visible_resources: tuple[ResourceView, ...]
    visible_agents: tuple[AgentView, ...]
    legal_actions: tuple[Action, ...] = field(init=False)
    public_rules: PublicRules

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "visible_tiles",
            tuple(sorted(self.visible_tiles, key=lambda t: yx_key(t.position))),
        )
        object.__setattr__(
            self,
            "visible_resources",
            tuple(sorted(self.visible_resources, key=lambda r: yx_key(r.position))),
        )
        object.__setattr__(
            self,
            "visible_agents",
            tuple(sorted(self.visible_agents, key=lambda a: (yx_key(a.position), a.agent_id))),
        )
        # 정렬을 마친 뒤에 계산한다. 정책이 받는 바로 그 관측으로 판정해야 "관측만으로 산출"이
        # 코드 구조로 보장된다(DD-09).
        object.__setattr__(self, "legal_actions", legal_actions(self))

    # LocalView ----------------------------------------------------------------

    def self_position(self) -> Position:
        return self.self_state.position

    def self_energy(self) -> int:
        return self.self_state.energy

    def max_energy(self) -> int:
        return self.public_rules.max_energy

    def in_bounds(self, p: Position) -> bool:
        return 0 <= p.x < self.public_rules.width and 0 <= p.y < self.public_rules.height

    def tile_at(self, p: Position) -> TileType:
        """보이는 칸 `p`의 타일. 보이지 않거나 맵 밖이면 `KeyError`."""
        for view in self.visible_tiles:
            if view.position == p:
                return view.tile
        raise KeyError(p)

    def resource_at(self, p: Position) -> Resource | None:
        """보이는 칸 `p`의 자원, 없으면 `None`. 보이지 않는 칸이면 `KeyError`."""
        self.tile_at(p)
        for view in self.visible_resources:
            if view.position == p:
                return Resource(view.type, view.amount)
        return None

    def is_occupied(self, p: Position) -> bool:
        """보이는 칸 `p`에 다른 ACTIVE Agent가 있는가. 보이지 않는 칸이면 `KeyError`."""
        self.tile_at(p)
        return any(view.position == p for view in self.visible_agents)

    # 기록 ---------------------------------------------------------------------

    def to_dict(self) -> dict[str, object]:
        """기록(F08)과 이후 LLM 입력용 JSON 구조. 좌표는 `[x, y]`, Enum은 이름(DD-13)."""
        me = self.self_state
        return {
            "tick": self.tick,
            "self_state": {
                "agent_id": me.agent_id,
                "position": _xy(me.position),
                "energy": me.energy,
                "inventory": me.inventory,
            },
            "visible_tiles": [
                {"position": _xy(t.position), "tile": t.tile.name} for t in self.visible_tiles
            ],
            "visible_resources": [
                {"position": _xy(r.position), "type": r.type.name, "amount": r.amount}
                for r in self.visible_resources
            ],
            "visible_agents": [
                {"agent_id": a.agent_id, "position": _xy(a.position)} for a in self.visible_agents
            ],
            "legal_actions": [action.to_dict() for action in self.legal_actions],
            "public_rules": self.public_rules.to_dict(),
        }


def _visible_cells(spec: WorldSpec, center: Position) -> tuple[Position, ...]:
    """`center`에서 맨해튼 거리 `vision_radius` 이내이고 맵 안인 칸을 `(y, x)` 순으로."""
    r = spec.rules.vision_radius
    cells = []
    for dy in range(-r, r + 1):
        span = r - abs(dy)
        for dx in range(-span, span + 1):
            p = Position(center.x + dx, center.y + dy)
            if spec.grid.in_bounds(p):
                cells.append(p)
    return tuple(cells)


def build_observation(
    spec: WorldSpec, state: WorldState, agent_id: str, public_rules: PublicRules
) -> Observation:
    """`state`(Tick 시작 스냅샷)에서 `agent_id`가 보는 관측.

    없는 Agent면 `KeyError`, ACTIVE가 아니면 `ValueError`다. `public_rules`가 `spec`과 맞지 않거나
    (`public_rules_from(spec, ...)`과 다르면) `vision_radius < 1`이면 `ValueError`다. 반경 0이면
    인접 칸이 안 보여 legal_actions를 관측만으로 정할 수 없다(DD-09).
    """
    me = state.agent(agent_id)
    if me.status is not AgentStatus.ACTIVE:
        raise ValueError(f"ACTIVE가 아닌 {agent_id}({me.status.name})의 관측은 만들지 않는다")
    expected = public_rules_from(spec, public_rules.score_loot, public_rules.score_extraction)
    if public_rules != expected:
        raise ValueError(f"public_rules가 spec과 다르다: {public_rules} != {expected}")
    if spec.rules.vision_radius < 1:
        raise ValueError(f"vision_radius는 1 이상이어야 한다: {spec.rules.vision_radius}")

    cells = _visible_cells(spec, me.position)
    seen = frozenset(cells)  # 포함 검사에만 쓴다(DD-14)
    return Observation(
        tick=state.tick + 1,
        self_state=SelfView(me.agent_id, me.position, me.energy, me.inventory),
        visible_tiles=tuple(TileView(p, spec.grid.tile_at(p)) for p in cells),
        visible_resources=tuple(
            ResourceView(p, state.resources[p].type, state.resources[p].amount)
            for p in cells
            if p in state.resources
        ),
        visible_agents=tuple(
            AgentView(a.agent_id, a.position)
            for a in state.agents
            if a.agent_id != agent_id and a.status is AgentStatus.ACTIVE and a.position in seen
        ),
        public_rules=public_rules,
    )


def build_all(
    spec: WorldSpec, state: WorldState, public_rules: PublicRules
) -> dict[str, Observation]:
    """같은 `state`에서 모든 ACTIVE Agent의 관측을 agent_id 순 dict로 만든다."""
    return {
        agent_id: build_observation(spec, state, agent_id, public_rules)
        for agent_id in state.active_ids()
    }
