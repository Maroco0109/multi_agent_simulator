# F01 — 도메인 모델과 결정론 키트

Phase 1 · 의존: F00 · PLAN §4.2, §5.1~5.3, §8.3

## 목적

모든 기능이 공유하는 불변 상태 모델과, 결정론을 보장하는 시드 파생·난수·체크섬 도구를 만든다.

## 범위

포함
- `core/models.py`: Enum, `Position`, `Resource`, `AgentState`, `GridMap`, `Rules`, `WorldSpec`, `WorldState`
- `core/rng.py`: `derive_seed`, `DeterministicRng`
- `core/canonical.py`: 정규화 JSON, `static_hash`, `state_checksum`
- 코어 import 경계 테스트

범위 밖
- 행동·Outcome 타입 → F03, 관측 타입 → F04, 상태 전이 → F05, 맵 파싱 → F02

## 구현 단계

1. Enum과 값 타입: `Direction`(DD-01, `dx`·`dy` 속성), `TileType`, `ResourceType`, `AgentStatus`, `Position(NamedTuple: x, y)`와 `Position.moved(direction)`. → 완료: T-F01-01 통과.
2. frozen dataclass: `Resource`, `AgentState`(DD-18: policy_id 없음), `GridMap`, `Rules`, `WorldSpec`, `WorldState`. `WorldState.create()`는 입력을 복사해 Agent를 id순 tuple로, 자원을 `(y, x)`순 `MappingProxyType`으로 만든다. → 완료: T-F01-02 통과.
3. `rng.py`: DD-11, DD-12대로 구현한다. → 완료: T-F01-03, T-F01-04 통과.
4. `canonical.py`: DD-13대로 구현한다. → 완료: T-F01-05 통과.
5. 결정론·경계 테스트: T-F01-06, T-F01-07. → 완료: 두 테스트 통과, `mypy --strict` 통과.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F01-01 | `Direction` 오프셋과 순서 | N=(0,-1), E=(1,0), S=(0,1), W=(-1,0), `tuple(Direction) == (N, E, S, W)` |
| T-F01-02 | 불변성 | 필드 대입 시 `FrozenInstanceError`, `state.resources[p] = ...` 시 `TypeError`, `create()`에 넘긴 dict를 나중에 바꿔도 상태 불변 |
| T-F01-03 | `derive_seed` | 같은 입력 → 같은 값. `("world","exit")` ≠ `("world","resources")`. `("a","bc")` ≠ `("ab","c")`. 정수 `1` ≠ 문자열 `"1"`. 결과 범위 0 ≤ v < 2^63. 구현 시 한 번 계산한 골든 값 3개를 고정해 인코딩이 바뀌면 실패 |
| T-F01-04 | `DeterministicRng` | 같은 시드 → 같은 수열. `randbelow(n)`이 n=1..50에서 [0, n). `randbelow(0)`은 `ValueError`. `shuffle` 결과가 입력의 순열이고 입력을 바꾸지 않음. 시드 7로 `randbelow(3)` 30,000회 시 각 값 비율이 1/3 ± 0.02 |
| T-F01-05 | 정규화 | 키 삽입 순서만 다른 dict 두 개의 `canonical_json`이 같음. float 포함 시 `TypeError`. Enum은 `.name`, 좌표는 list로 직렬화 |
| T-F01-06 | 프로세스 간 결정론 | `PYTHONHASHSEED=0`과 `=12345`로 띄운 하위 프로세스에서 같은 표본 상태의 `state_checksum`과 `derive_seed` 값이 같음 |
| T-F01-07 | 코어 import 경계 | `src/mas_sandbox/core/*.py`의 import가 표준 라이브러리(`sys.stdlib_module_names`)와 `mas_sandbox.core`뿐 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. 이 기능만으로 PLAN 체크박스를 체크하지 않는다(14.1 "시드·입력 순서 결정론"은 F05와 함께 체크).

## 인터페이스 (초안)

```python
class Direction(Enum):
    N = (0, -1); E = (1, 0); S = (0, 1); W = (-1, 0)

class Position(NamedTuple):
    x: int
    y: int
    def moved(self, d: Direction) -> "Position": ...

def yx_key(p: Position) -> tuple[int, int]: ...   # 칸 정렬 키 (y, x). Position 기본 정렬은 (x, y)라서 칸 정렬에는 이것을 쓴다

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
    width: int
    height: int
    tiles: tuple[tuple[TileType, ...], ...]   # tiles[y][x]
    def in_bounds(self, p: Position) -> bool: ...
    def tile_at(self, p: Position) -> TileType: ...

@dataclass(frozen=True)
class Rules:
    max_ticks: int; initial_energy: int; max_energy: int
    energy_per_tick: int; supply_gain: int; vision_radius: int   # LOOT는 항상 +1 (DD-03)

@dataclass(frozen=True)
class WorldSpec:            # 에피소드 동안 변하지 않는 것. 정책에 직접 넘기지 않는다.
    grid: GridMap
    rules: Rules
    agent_ids: tuple[str, ...]
    collision_seed: int

@dataclass(frozen=True)
class WorldState:           # Tick마다 새로 만든다
    tick: int
    agents: tuple[AgentState, ...]               # agent_id 순
    resources: Mapping[Position, Resource]       # (y, x) 순, 읽기 전용
    @classmethod
    def create(cls, tick: int, agents: Iterable[AgentState],
               resources: Mapping[Position, Resource]) -> "WorldState": ...
    def agent(self, agent_id: str) -> AgentState: ...
    def active_ids(self) -> tuple[str, ...]: ...

def derive_seed(root: int, *labels: str | int) -> int: ...
class DeterministicRng:
    def __init__(self, seed: int) -> None: ...
    def randbelow(self, n: int) -> int: ...
    def choice(self, seq: Sequence[T]) -> T: ...
    def shuffle(self, seq: Sequence[T]) -> list[T]: ...

def canonical_json(obj: object) -> str: ...
def static_hash(spec: WorldSpec) -> str: ...
def state_to_canonical(spec_hash: str, state: WorldState) -> dict[str, object]: ...
def state_checksum(spec_hash: str, state: WorldState) -> str: ...
```

## 위험·미결정

- `DeterministicRng`의 인코딩을 바꾸면 모든 기록의 재현이 깨진다. 바꿔야 하면 접두어 버전(`v1`)을 올리고 F08의 `schema_version`도 올린다.
