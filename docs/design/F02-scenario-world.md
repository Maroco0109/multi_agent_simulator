# F02 — 시나리오 설정과 월드 생성

Phase 1 · 의존: F01 · PLAN §5.1, §5.3, §6.1, §6.2, §15

## 목적

TOML 설정과 ASCII 맵에서 같은 시드면 항상 같은 초기 월드(`WorldSpec`, tick 0 `WorldState`)를 만들고, `resource_race` 점수 함수를 제공한다.

## 범위

포함
- `scenarios/maps.py`: 맵 파싱·검증 (DD-16)
- `scenarios/config.py`: `ScenarioConfig` 로드·검증·덮어쓰기 (DD-19)
- `scenarios/resource_race.py`: `generate_world()`, `score()`
- `configs/resource_race.toml`, `configs/maps/resource_race_01.txt`

범위 밖
- 시나리오 공통 인터페이스(Protocol) → 두 번째 시나리오가 생기는 F14에서 이 모듈을 첫 구현으로 삼아 추출한다. 지금 만들지 않는다(PLAN §0 과도한 추상화 회피).
- 절차적 맵 생성, 복수 맵 → Phase 4 이후

## 구현 단계

1. `parse_map(text)`: 문자 `# . E 1-9`만 허용하고 직사각형인지 확인한 뒤 `ParsedMap`(격자, 좌석순 시작점, 탈출구 후보)을 만든다. 오류는 줄·열을 담은 `MapError`. → 완료: T-F02-01, T-F02-02 통과.
2. `validate_map(parsed, agents, exit_count, resources)`: 시작 표식 `1..agents`가 모두 있음, 탈출구 후보 ≥ `exit_count`, 시작점과 탈출구 후보가 하나의 4방향 연결 영역에 있음, 자원 후보 칸 수 ≥ 필요한 자원 칸 수. 실패는 재시도하지 않고 오류다. → 완료: T-F02-03 통과.
3. 아래 맵 초안을 `configs/maps/resource_race_01.txt`로 저장한다. → 완료: T-F02-04 통과.
4. `load_scenario_config(path, overrides)`: 아래 키 표대로 기본값 → 파일 → 덮어쓰기 순으로 합치고 검증한다. → 완료: T-F02-05 통과.
5. `generate_world(config, parsed_map, root_seed)`: 탈출구 선택(DD-17) → 자원 배치(DD-15) → 좌석순 Agent 배치(DD-16) → `collision_seed`(DD-12). 자원 후보 = 연결 영역의 EMPTY 칸 중 시작점·모든 탈출구 후보를 뺀 칸. → 완료: T-F02-06 통과.
6. `score(agent, weights)`: PLAN §6.2. → 완료: T-F02-07 통과.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F02-01 | 초안 맵 파싱 | 20×20, 시작점 `[(2,2), (17,2), (2,17)]`, 탈출구 후보 `[(10,0), (0,10), (19,10), (10,19)]`(`(y,x)`순), 벽 36칸 |
| T-F02-02 | 잘못된 맵 | 길이가 다른 줄 → 그 줄 번호를 담은 `MapError`. 허용하지 않는 문자 `X` → 줄·열 포함 오류 |
| T-F02-03 | 검증 실패 | 시작 표식 2 누락(agents=3) / 벽으로 둘러싸인 시작점 / `exit_count=5`(후보 4) / 자원 칸 부족 → 각각 원인을 담은 오류 |
| T-F02-04 | 맵 공정성 | 각 시작점에서 탈출구 후보까지 BFS 거리 평균의 최댓값 − 최솟값 ≤ 2 (초안 실측 17.5 / 17.0 / 17.0) |
| T-F02-05 | 설정 | 알 수 없는 키 `energy.maxx` → 그 경로를 담은 오류. `vision.radius = 0` → 키·값·허용 범위를 담은 오류. 기본값 < 파일 < 덮어쓰기 우선순위 |
| T-F02-06 | 월드 생성 | 같은 시드 → `state_checksum` 동일. 시드 1000~1029에서 선택된 탈출구 위치가 2종류 이상. SUPPLY 8칸·LOOT 12칸·각 수량 1. 자원이 벽·시작점·탈출구 후보에 없음. 모든 자원이 모든 시작점에서 도달 가능. Agent는 좌석 시작점에 에너지 100·인벤토리 0·ACTIVE |
| T-F02-07 | 점수 | 탈출 + LOOT 3 → 50. 소진 + LOOT 5 → 0. 탈출 + LOOT 0 → 20. 시간 초과 + LOOT 2 → 0 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 1의 "고정 맵 및 시드 기반 초기 자원 배치"를 체크한다.

## 설정 키

| 키 | 기본값 | 허용 범위 |
|---|---|---|
| `scenario.name` | `"resource_race"` | 등록된 시나리오 |
| `scenario.map` | `"maps/resource_race_01.txt"` | 설정 파일 기준 상대 경로, 존재해야 함 |
| `scenario.agents` | 3 | 1 ≤ n ≤ 맵의 시작 표식 수 |
| `scenario.max_ticks` | 200 | 1~10000 |
| `energy.initial` / `energy.max` | 100 / 100 | 1 ≤ initial ≤ max ≤ 10000 |
| `energy.per_tick` | 1 | ≥ 1 |
| `energy.supply_gain` | 20 | ≥ 1 |
| `vision.radius` | 3 | 1~20 (DD-09가 1 이상을 요구) |
| `resources.supply_cells` / `supply_stack` | 8 / 1 | ≥ 0 / ≥ 1 |
| `resources.loot_cells` / `loot_stack` | 12 / 1 | ≥ 0 / ≥ 1 |
| `exits.count` | 1 | 1 ≤ n ≤ 후보 수 |
| `score.loot` / `score.extraction` | 10 / 20 | 정수 ≥ 0 |

## 맵 초안 (`configs/maps/resource_race_01.txt`)

```text
..........E.........
....................
..1.....####.....2..
........#..#........
....................
..###..........###..
....#..........#....
....#....##....#....
.........##.........
....................
E.......#..#.......E
........#..#........
....................
..##............##..
...#....####....#...
...#............#...
....................
..3.................
....................
..........E.........
```

테두리 벽은 두지 않는다(맵 밖 이동은 `OUT_OF_BOUNDS`로 따로 기록된다). 시드마다 탈출구 하나가 정해지면 좌석 간 거리 차가 커지므로(예: 탈출구 `(19,10)`이면 좌석 1·2·3의 거리 25·10·24) 공정성은 시드 반복과 좌석 교대(DD-29)로 맞춘다.

## 인터페이스 (초안)

```python
@dataclass(frozen=True)
class ParsedMap:
    grid: GridMap                        # 탈출구 후보 칸은 TileType.EMPTY로 둔다
    starts: tuple[Position, ...]         # 좌석 1부터
    exit_candidates: tuple[Position, ...]

@dataclass(frozen=True)
class ScoreWeights:
    loot: int = 10
    extraction: int = 20

@dataclass(frozen=True)
class ScenarioConfig:
    name: str; map_path: Path; agents: int; rules: Rules
    supply_cells: int; supply_stack: int; loot_cells: int; loot_stack: int
    exit_count: int; score: ScoreWeights
    def to_dict(self) -> dict[str, object]: ...   # manifest 기록용

def parse_map(text: str) -> ParsedMap: ...
def load_scenario_config(path: Path, overrides: Mapping[str, object] = {}) -> ScenarioConfig: ...
def generate_world(config: ScenarioConfig, parsed: ParsedMap, root_seed: int) -> tuple[WorldSpec, WorldState]: ...
def score(agent: AgentState, weights: ScoreWeights) -> int: ...
```

## 위험·미결정

- DD-17(탈출구 시드 선택)은 사용자 확인 대기다. 거절되면 `exits.count`를 후보 수와 같게 두거나 후보를 1개만 남긴 맵을 쓰면 되고 코드 변경은 없다.
- 자원 수·탈출구 수 균형은 PLAN D09에서 기준선 실험 뒤 조정한다.
