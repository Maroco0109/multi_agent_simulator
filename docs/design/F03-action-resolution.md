# F03 — 행동 검증과 충돌 해소

Phase 1 · 의존: F01 · PLAN §5.4, §5.6

## 목적

행동 타입과 Outcome을 정의하고, Tick 시작 스냅샷과 우선순위가 주어지면 각 Agent의 행동이 성공했는지, 실패했다면 왜인지를 결정한다.

## 범위

포함
- `core/actions.py`: `ActionType`, `Action`, `ActionParseError`, `Outcome`, `LocalView` Protocol, `precondition_failure()`
- `core/resolver.py`: `WorldView`(월드 상태용 `LocalView`), `resolve()`

범위 밖
- 우선순위 계산(DD-07)과 상태 반영 → F05. 여기서는 우선순위를 인자로 받는다.
- 관측용 `LocalView` 구현 → F04
- 교환·연쇄 이동 허용 규칙 → PLAN §5.6 후속 Phase(현재 미정)

## 구현 단계

1. `Action`: 생성자 검증(MOVE는 direction 필수, 나머지는 direction 금지), `Action.move(d)`·`collect()`·`wait()`·`extract()`, `to_dict()`/`from_dict()`. `from_dict`는 Phase 5 LLM 응답 파싱에 다시 쓰이므로 알 수 없는 키·타입·방향을 모두 `ActionParseError`로 거절한다. → 완료: T-F03-01 통과.
2. `Outcome` Enum(DD-06)과 `precondition_failure(view, action)`(뷰가 "자기 자신"을 안다). 판정 순서는 MOVE: `OUT_OF_BOUNDS → BLOCKED_WALL → BLOCKED_OCCUPIED`, COLLECT: `NO_RESOURCE → SUPPLY_FULL`, EXTRACT: `NOT_ON_EXIT`, WAIT: 항상 통과. → 완료: T-F03-02 통과.
3. `WorldView(spec, state, agent_id)`: Tick 시작 상태 기준, 점유는 다른 ACTIVE Agent만 본다(DD-04). → 완료: T-F03-03 통과.
4. `resolve(spec, state, actions, priority)`: ① 정렬된 agent_id 순으로 전제조건 판정 ② 살아남은 MOVE를 목적지별로 묶어 둘 이상이면 `priority`에서 가장 앞선 Agent만 성공, 나머지는 `COLLISION_LOST` ③ 실패의 `applied`는 `WAIT`. → 완료: T-F03-04~T-F03-06 통과.

Tick 시작 시 점유된 칸으로의 이동은 2단계에서 이미 실패하므로, 위치 교환과 연쇄 이동은 별도 코드 없이 불허된다. 남는 경쟁은 "같은 빈 칸"뿐이다.

## 인수 테스트

5×5 테스트용 상태는 `tests/fixtures`의 작은 맵 또는 `WorldState.create()`로 직접 만든다.

| ID | 검증 | 기대값 |
|---|---|---|
| T-F03-01 | `Action` 파싱 | `{"type":"MOVE","direction":"E"}` 왕복 동일. `{"type":"MOVE"}`, `{"type":"JUMP"}`, `{"type":"WAIT","direction":"N"}`, 키 추가 → `ActionParseError`. `Action(MOVE, None)` 생성 → `ValueError` |
| T-F03-02 | 정적 실패 | `(0,0)`에서 MOVE N → `OUT_OF_BOUNDS`. 벽 쪽 → `BLOCKED_WALL`. 자원 없는 칸 COLLECT → `NO_RESOURCE`. 에너지 100에서 SUPPLY COLLECT → `SUPPLY_FULL`. 에너지 100에서 LOOT COLLECT → 성공. 탈출구 아닌 칸 EXTRACT → `NOT_ON_EXIT` |
| T-F03-03 | 점유 판정 | ACTIVE Agent가 있는 칸 → `BLOCKED_OCCUPIED`. EXHAUSTED·EXTRACTED Agent가 남긴 칸(이전 Tick에 비활성화) → 성공 |
| T-F03-04 | 같은 칸 경쟁 | a, b가 같은 빈 칸으로, priority `(b, a)` → b `SUCCESS`, a `COLLISION_LOST`. 셋이 경쟁하면 priority 첫 Agent만 성공 |
| T-F03-05 | 교환·연쇄 | a↔b 교환 → 둘 다 `BLOCKED_OCCUPIED`. a가 b의 칸으로, b는 빈 칸으로 → b `SUCCESS`, a `BLOCKED_OCCUPIED` |
| T-F03-06 | 입력 순서 무관 | 3 Agent 행동 맵의 삽입 순서 6가지 모두 같은 결과 |
| T-F03-07 | 성질 테스트 | `DeterministicRng`로 만든 무작위 5×5 상태·행동 500개에서: 성공한 이동의 목적지가 서로 다름, 성공한 이동은 벽·맵 밖·Tick 시작 점유 칸으로 가지 않음 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §14.1 "좌표 경계·벽 이동", "동일 목적지 충돌 단일 승자", "점유 칸 진입·교환·연쇄 이동 불허"를 체크하고, "잘못된 행동·정책 예외 fallback"은 F07과 함께 체크한다.

## 인터페이스 (초안)

```python
class ActionType(Enum):
    MOVE = "MOVE"; COLLECT = "COLLECT"; WAIT = "WAIT"; EXTRACT = "EXTRACT"

@dataclass(frozen=True)
class Action:
    type: ActionType
    direction: Direction | None = None
    def to_dict(self) -> dict[str, str]: ...
    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> "Action": ...

CANDIDATE_ACTIONS: tuple[Action, ...]   # 후보 7개, DD-09 순서. F04 legal_actions와 F05 T-F05-12가 쓴다

class Outcome(Enum):
    SUCCESS; OUT_OF_BOUNDS; BLOCKED_WALL; BLOCKED_OCCUPIED
    COLLISION_LOST; NO_RESOURCE; SUPPLY_FULL; NOT_ON_EXIT

class LocalView(Protocol):
    def self_position(self) -> Position: ...
    def self_energy(self) -> int: ...
    def max_energy(self) -> int: ...
    def in_bounds(self, p: Position) -> bool: ...
    def tile_at(self, p: Position) -> TileType: ...          # 보이지 않는 칸이면 KeyError
    def resource_at(self, p: Position) -> Resource | None: ...
    def is_occupied(self, p: Position) -> bool: ...          # 다른 ACTIVE Agent

def precondition_failure(view: LocalView, action: Action) -> Outcome | None: ...
def legal_actions(view: LocalView) -> tuple[Action, ...]: ...   # F04에서 추가. CANDIDATE_ACTIONS 중 위 함수를 통과하는 것, 같은 순서

@dataclass(frozen=True)
class Resolution:
    submitted: Action
    applied: Action
    outcome: Outcome

def resolve(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action],
            priority: Sequence[str]) -> dict[str, Resolution]: ...
```

구현 메모(F03): `resolve()`는 `actions`의 키가 ACTIVE Agent인지, `priority`가 행동한 Agent를 모두 한 번씩 담는지만 검사하고 어기면 `ValueError`다(`priority`가 문자열 하나면 `TypeError`). 행동을 내지 않은 ACTIVE Agent도 제자리를 점유한다. "ACTIVE Agent 전원이 정확히 한 번"(DD-08)은 F05 `step()`이 검사한다. 결과 dict는 agent_id 순이다.

## 위험·미결정

- `precondition_failure`는 DD-09에 따라 legal_actions(F04)와 공유하는 유일한 판정 함수다. 엔진 쪽에만 조건을 추가하면 legal_actions 보장이 깨지므로, 조건은 반드시 이 함수에 넣는다.
