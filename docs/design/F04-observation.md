# F04 — 관측과 정보 격리

Phase 1 · 의존: F03 · PLAN §5.7, §4.2

## 목적

각 Agent에게 Tick 시작 스냅샷에서 자기 시야만 담은 불변 `Observation`을 만들어 준다. 숨겨진 정보가 들어갈 경로가 없음을 테스트로 보인다.

## 범위

포함
- `core/observation.py`: 관측 dataclass들, `build_observation()`, `build_all()`, `Observation.to_dict()`
- `Observation`의 `LocalView` 구현과 legal_actions 산출(DD-09)

범위 밖
- 시야 차폐, 관측 노이즈 → PLAN D06 재검토 시
- 메시지 수신함(`inbox`) → F14
- 직전 행동 결과(`last_outcome`) → DD-10, Phase 5 재검토

## 구현 단계

1. dataclass: `SelfView`, `TileView`, `ResourceView`, `AgentView`, `PublicRules`, `Observation`(DD-10). 모든 컬렉션은 tuple. → 완료: T-F04-05 통과.
2. 시야 계산: `|dx| + |dy| <= vision_radius`이고 맵 안인 칸을 `(y, x)` 순으로 모은다. → 완료: T-F04-01 통과.
3. 자원·다른 Agent 채우기: 보이는 칸의 자원, 보이는 칸의 다른 ACTIVE Agent의 id·위치만. → 완료: T-F04-02, T-F04-03 통과.
4. `Observation`에 `LocalView` 메서드를 구현하고, 후보 7개(`CANDIDATE_ACTIONS`, MOVE N/E/S/W, COLLECT, EXTRACT, WAIT)를 `precondition_failure()`에 통과시켜 legal_actions를 만든다. 후보를 거르는 함수는 `core.actions.legal_actions(view)`이고, 관측은 자기 자신(관측 뷰)을 넘겨 부른다. → 완료: T-F04-06, T-F04-07 통과.
5. `public_rules_from(spec, score_loot, score_extraction)`와 `build_all(spec, state, public_rules)`: 같은 `state`에서 모든 ACTIVE Agent의 관측을 만든다. `to_dict()`는 기록(F08)과 이후 LLM 입력용 JSON 구조다. → 완료: T-F04-04, T-F04-08 통과.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F04-01 | 시야 칸 수 | radius 3, Agent `(10,10)` → 25칸. `(0,0)` → 10칸. `(0,10)` → 16칸 |
| T-F04-02 | 자원 노출 | 거리 3 자원은 보이고 거리 4는 안 보임. 보이는 자원은 (position, type, amount) |
| T-F04-03 | Agent 노출 | 거리 3의 ACTIVE Agent는 id·위치만. 거리 4, EXTRACTED, EXHAUSTED Agent는 없음. 자기 자신 없음 |
| T-F04-04 | 숨은 필드 없음 | `to_dict()`의 키를 재귀로 모은 집합이 허용 목록과 정확히 같음. `seed`, `collision_seed`, 다른 Agent의 `energy`·`inventory`·`status`·정책 정보가 없음 |
| T-F04-05 | 불변·격리 | 필드 대입 시 `FrozenInstanceError`. 관측을 만든 뒤 다음 상태로 진행해도 관측 내용 불변. 두 Agent의 관측이 가변 객체를 공유하지 않음(공유하는 것은 불변 객체뿐) |
| T-F04-06 | legal 순서 | 탈출구 위, 사방이 빈 칸 → `MOVE N, MOVE E, MOVE S, MOVE W, EXTRACT, WAIT` |
| T-F04-07 | legal 보장 | `DeterministicRng`로 만든 무작위 상태 200개 × Agent × 후보 7개: legal ⇔ `precondition_failure(WorldView) is None` |
| T-F04-08 | 동일 스냅샷 | `build_all`이 돌려준 모든 관측의 `tick`이 `state.tick + 1`이고, 다른 Agent 위치가 `state`의 위치와 같음 |
| T-F04-09 | 순수 함수 | 같은 `(spec, state, agent_id, public_rules)`로 두 번 만든 관측의 `to_dict()`가 같음 |
| T-F04-10 | 탈출구 인지 | 탈출구가 거리 4면 `visible_tiles`에 EXIT 없음, 거리 3이면 있음 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §14.1 "시야 밖 자원·다른 Agent 내부 상태 비노출", "관측 객체 변경이 원본에 무영향"을 체크하고, "같은 Tick 동일 스냅샷 관측"은 F07과 함께 체크한다. PLAN §13 Phase 1의 "관측 생성"은 F03·F05와 함께 체크한다.

## 인터페이스 (초안)

```python
@dataclass(frozen=True)
class SelfView:
    agent_id: str; position: Position; energy: int; inventory: int

@dataclass(frozen=True)
class TileView:
    position: Position; tile: TileType

@dataclass(frozen=True)
class ResourceView:
    position: Position; type: ResourceType; amount: int

@dataclass(frozen=True)
class AgentView:
    agent_id: str; position: Position

@dataclass(frozen=True)
class PublicRules:
    width: int; height: int; max_ticks: int; max_energy: int
    energy_per_tick: int; supply_gain: int; vision_radius: int
    n_agents: int; score_loot: int; score_extraction: int

@dataclass(frozen=True)
class Observation:               # LocalView 구현
    tick: int
    self_state: SelfView
    visible_tiles: tuple[TileView, ...]
    visible_resources: tuple[ResourceView, ...]
    visible_agents: tuple[AgentView, ...]
    legal_actions: tuple[Action, ...]   # field(init=False): 생성할 때 legal_actions(self)로 계산
    public_rules: PublicRules
    def to_dict(self) -> dict[str, object]: ...

def build_observation(spec: WorldSpec, state: WorldState, agent_id: str,
                      public_rules: PublicRules) -> Observation: ...
def build_all(spec: WorldSpec, state: WorldState,
              public_rules: PublicRules) -> dict[str, Observation]: ...
```

```python
def public_rules_from(spec: WorldSpec, score_loot: int, score_extraction: int) -> PublicRules: ...
```

구현 메모(F04):
- `build_observation()`은 없는 Agent면 `KeyError`, ACTIVE가 아니면 `ValueError`, `public_rules`가 `public_rules_from(spec, 그 점수 가중치)`와 다르면 `ValueError`, `vision_radius < 1`이면 `ValueError`다. 규칙 검사는 F10이 기록에서 다시 만든 `spec`과 `public_rules`가 어긋났을 때 정책에 틀린 사전 지식이 들어가는 것을 막는다.
- `Observation`의 `LocalView` 메서드는 보이는 칸만 답한다. `tile_at`·`resource_at`·`is_occupied` 모두 보이지 않는 칸이면 `KeyError`다("없음"과 "모름"을 섞지 않는다). `in_bounds`는 공개된 맵 크기로 답한다.
- `Observation`은 생성할 때 목록을 tuple로 복사하고 `(y, x)` 순으로 정렬한다(`visible_agents`는 같은 칸이 없으므로 위치 순). 손으로 만든 관측(F06 테스트)도 같은 순서가 된다.
- `legal_actions`는 생성자 인자가 아니라 `field(init=False)`이고, `__post_init__`에서 관측 자신을 뷰로 `legal_actions(self)`를 불러 채운다. 손으로 만든 관측도 자기 칸 정보와 어긋난 legal_actions를 가질 수 없고(독립 리뷰 지적), 대신 현재 칸과 맵 안 인접 칸이 `visible_tiles`에 없으면 생성할 때 `KeyError`다.
- `to_dict()`: 좌표는 `[x, y]`, Enum은 이름, 행동은 `Action.to_dict()`. 초안 맵 시드 42의 tick 0 관측은 정규화 JSON으로 Agent당 약 1.3~1.4KB다.

`PublicRules`의 점수 가중치는 시나리오(F02)가 알고 코어는 모른다. 그래서 `public_rules_from()`은 정수 두 개를 받고, Runner(F07)가 `ScenarioConfig.score`로 한 번 호출해 넘긴다. F08은 그 결과를 `initial_state.json`의 `public_rules`에 기록하고, F10·F11은 관측을 다시 계산할 때 이 기록을 쓴다.

## 위험·미결정

- 관측 크기(radius 3에서 칸 25개)는 작지만 `to_dict()`를 매 Tick 기록하면 실험 전체 용량이 커진다. 기록 여부는 DD-20의 `record_observations`로 조절한다.
