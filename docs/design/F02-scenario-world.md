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
5. `generate_world(config, root_seed)`(맵은 `config.parsed_map`): 탈출구 선택(DD-17) → 자원 배치(DD-15) → 좌석순 Agent 배치(DD-16) → `collision_seed`(DD-12). 자원 후보 = 연결 영역의 EMPTY 칸 중 시작점·모든 탈출구 후보를 뺀 칸. → 완료: T-F02-06 통과.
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

## 인터페이스 (F02 구현 기준)

```python
# scenarios/maps.py
class MapError(ValueError): line: int | None; column: int | None   # 1부터 센 줄·열

@dataclass(frozen=True)
class ParsedMap:
    grid: GridMap                        # 탈출구 후보·시작점 칸은 TileType.EMPTY로 둔다
    starts: tuple[Position, ...]         # 좌석 번호 오름차순
    seats: tuple[int, ...]               # starts[i]의 좌석 번호. 빠진 번호는 validate_map이 잡는다
    exit_candidates: tuple[Position, ...]  # (y, x) 순
    def start_of(self, seat: int) -> Position: ...

def parse_map(text: str) -> ParsedMap: ...                       # 줄은 "\n"으로만 나눔("\r\n" 허용)
def parse_map_bytes(data: bytes) -> ParsedMap: ...               # UTF-8(BOM 허용)
def read_map(path: Path) -> ParsedMap: ...
def distances_from(grid: GridMap, start: Position) -> dict[Position, int]: ...  # 4방향 BFS
def resource_candidates(parsed: ParsedMap) -> tuple[Position, ...]: ...         # (y, x) 순
def validate_map(parsed: ParsedMap, agents: int, exit_count: int, resources: int) -> None: ...

# scenarios/config.py
class ConfigError(ValueError): key: str | None               # 점 경로 키

@dataclass(frozen=True)
class ScoreWeights:
    loot: int = 10
    extraction: int = 20

@dataclass(frozen=True)
class ScenarioConfig:
    name: str; map_ref: str; map_path: Path
    parsed_map: ParsedMap; map_sha256: str                       # 로드할 때 한 번 읽은 맵과 원본 바이트의 SHA-256
    agents: int; rules: Rules
    supply_cells: int; supply_stack: int; loot_cells: int; loot_stack: int
    exit_count: int; score: ScoreWeights
    def to_dict(self) -> dict[str, dict[str, int | str]]: ...   # manifest 기록용, 설정 파일과 같은 구조

def load_scenario_config(path: Path, overrides: Mapping[str, object] | None = None) -> ScenarioConfig: ...

# scenarios/resource_race.py
def agent_id_for(seat: int) -> str: ...                          # 1 → "agent_01"
def generate_world(config: ScenarioConfig, root_seed: int) -> tuple[WorldSpec, WorldState]: ...
def score(agent: AgentState, weights: ScoreWeights) -> int: ...
```

- `map_ref`는 설정에 적힌 그대로의 맵 경로(설정 파일 기준 상대 경로만 허용, manifest 기록용), `map_path`는 그것을 설정 파일 위치에서 푼 절대 경로다.
- `load_scenario_config()`는 맵 파일을 한 번 읽어 `parsed_map`과 `map_sha256`(원본 바이트의 SHA-256)으로 들고 있고, `scenario.agents`·`exits.count`의 위쪽 한계와 `validate_map()`을 확인한다. 맵 오류도 `ConfigError`로 바꿔 내므로 CLI(F07)는 설정 로드에서 `ConfigError`만 잡으면 된다. `generate_world()`는 파일을 다시 읽지 않으므로, 같은 설정으로 돌리는 에피소드는 도중에 맵 파일이 바뀌어도 같은 격자를 쓴다. F08 manifest의 `map_sha256`은 `config.map_sha256`을 쓴다.
- `overrides`는 점 경로 키(`{"scenario.max_ticks": 30}`)와 중첩 표(`{"scenario": {"max_ticks": 30}}`)를 모두 받는다. 같은 키가 두 형태로 두 번 오면 오류다. `config.to_dict()`를 그대로 넘기면 같은 설정이 된다. 값이 `None`인 항목(예: 주지 않은 CLI 옵션)은 타입 오류가 되므로 호출하는 쪽이 빼고 넘긴다.
- 연결 검사는 쓰는 좌석(`1..agents`)과 모든 탈출구 후보만 본다. 자원 후보에서는 쓰지 않는 좌석을 포함한 모든 시작 표식과 모든 탈출구 후보를 뺀다. 그래서 Agent 수를 바꿔도 같은 시드의 자원 배치는 같다.

## 위험·미결정

- DD-17(탈출구 시드 선택)은 사용자 확인 대기다. 거절되면 `exits.count`를 후보 수와 같게 두거나 후보를 1개만 남긴 맵을 쓰면 되고 코드 변경은 없다.
- 자원 수·탈출구 수 균형은 PLAN D09에서 기준선 실험 뒤 조정한다.
