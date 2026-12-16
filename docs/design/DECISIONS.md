# 세부 설계 결정 (DD)

PLAN.md가 정하지 않았거나 두 가지 이상으로 읽히는 규칙을 하나로 고정한 목록이다. 기능 문서(Fxx)는 규칙을 다시 쓰지 않고 `DD-xx`로 가리킨다.

- 상태 표기: **채택** = 구현 기본값. **확인 필요** = 기본값으로 진행하되 사용자가 바꿀 수 있는 항목(REVIEW.md "사용자 결정 필요"에 같이 올라 있음). **PLAN 변경** = PLAN 문장과 다르게 정한 항목. PLAN §19에 반영할 때까지는 이 문서가 우선한다.
- 결정을 바꿀 때는 이 파일의 해당 항목만 고치고, 영향 기능의 테스트를 다시 실행한다.
- PLAN §19의 D01~D09와 섞이지 않도록 번호를 `DD-`로 시작한다.

## 1. 좌표와 시간

**DD-01 좌표·방향 — 채택**
`(x, y)`, 좌상단 `(0, 0)`, y는 아래로 증가한다. `Direction`은 `N=(0,-1)`, `E=(1,0)`, `S=(0,1)`, `W=(-1,0)`. 방향이 순서에 영향을 주는 모든 곳(legal_actions, BFS 이웃 확장)은 `N, E, S, W` 순서를 쓴다.
이유: PLAN §5.1은 원점만 정했고 §5.4는 "상하좌우", §8.2는 `"E"`를 써서 표기가 섞여 있다. (영향: F01, F03, F06)

**DD-02 Tick 번호와 생존 Tick — 채택**
`WorldState.tick`은 끝난 Tick 수다. 초기 상태가 `tick=0`이고, Tick `t`(1..`max_ticks`)를 처리하면 `tick=t`인 상태가 나온다. `Observation.tick`과 이벤트의 `tick`은 지금 결정하는 `t`다. Survival Ticks는 입력 상태에서 ACTIVE였던 Tick 수(= 결정 횟수)다. 보급 없이 에너지 100으로 시작하면 Tick 100에서 소진되고 Survival Ticks는 100이다.
이유: PLAN은 "최대 200 Tick", "마지막 Tick"만 말해서 0/1 기준이 갈린다. (영향: F04, F05, F09)

## 2. 상태 전이

**DD-03 Agent별 처리 순서와 상태 우선순위 — 채택**
충돌 해소(F03) 뒤 각 Agent에 다음을 순서대로 적용한다.
1. 행동 효과: 이동 성공이면 위치 변경. `COLLECT` 성공이면 스택 1 감소 후 SUPPLY는 `energy = min(energy + supply_gain, max_energy)`, LOOT는 `inventory + 1`. `EXTRACT` 성공이면 `EXTRACTED`로 바꾸고 여기서 끝낸다(에너지 소모 없음).
2. `energy -= energy_per_tick`
3. `energy <= 0`이면 `energy = 0`, `EXHAUSTED`
4. `t == max_ticks`이고 아직 ACTIVE면 `TIMED_OUT`

따라서 우선순위는 `EXTRACTED > EXHAUSTED > TIMED_OUT`이다. 예: 에너지 1에서 SUPPLY 수집 → 20, ACTIVE. 에너지 1에서 탈출 → EXTRACTED, 에너지 1. 마지막 Tick에 에너지 1로 WAIT → EXHAUSTED(TIMED_OUT 아님).
이유: PLAN §5.4는 "상한 적용"과 "행동 후 1 소모"의 순서, 그리고 마지막 Tick에 소진과 시간 초과가 겹칠 때의 판정을 정하지 않았다. (영향: F05)

**DD-04 비활성 Agent — 채택**
EXTRACTED·EXHAUSTED·TIMED_OUT이 된 Agent는 그 Tick이 끝나는 시점에 격자 점유에서 빠진다. 같은 Tick 안에서는 Tick 시작 점유 규칙(PLAN §5.6)에 따라 여전히 막는 칸이다. 마지막 위치와 인벤토리는 기록에 남지만 EXHAUSTED·TIMED_OUT의 인벤토리는 점수에 들어가지 않는다. 비활성 Agent는 관측에도 나오지 않는다.
이유: "점유 충돌 대상에서 제거"의 시점이 PLAN에 없다. (영향: F03, F04, F05)

**DD-05 SUPPLY 만충 규칙 — 채택**
에너지가 `max_energy`일 때 SUPPLY `COLLECT`는 `SUPPLY_FULL`로 실패하고 legal_actions에서도 빠진다. DD-03 때문에 첫 Tick이 지나면 에너지는 항상 `max_energy - 1` 이하라서 이 규칙은 사실상 Tick 1에만 적용된다. 에너지 81 이상에서 수집하면 회복량 일부가 버려진다. PLAN 문구를 그대로 따르고 균형 조정은 PLAN D09에서 다룬다.
(영향: F03, F05)

## 3. 행동과 충돌

**DD-06 Outcome 분류와 지표 매핑 — PLAN 변경 (§5.6, §9.1)**

| Outcome | 조건 | 지표 분류 |
|---|---|---|
| `SUCCESS` | 행동 성공 | - |
| `OUT_OF_BOUNDS` | 이동 목적지가 맵 밖 | Invalid |
| `BLOCKED_WALL` | 이동 목적지가 WALL | Invalid |
| `BLOCKED_OCCUPIED` | 목적지를 Tick 시작 시 다른 ACTIVE Agent가 점유 | Invalid |
| `COLLISION_LOST` | 같은 빈 칸 경쟁에서 패배 | Conflict |
| `NO_RESOURCE` | 현재 칸에 자원 없음 | Invalid |
| `SUPPLY_FULL` | DD-05 | Invalid |
| `NOT_ON_EXIT` | 현재 칸이 탈출구가 아님 | Invalid |

실패한 행동의 `applied_action`은 `WAIT`이고 에너지는 그대로 소모된다. `BLOCKED_OCCUPIED`는 관측으로 미리 알 수 있는 실패라서 Conflict가 아니라 Invalid로 센다(PLAN §5.6은 이를 충돌 절에 두었지만 §9.1 Conflict Rate는 `COLLISION_LOST`만 센다).
정책 예외나 잘못된 반환값은 엔진 Outcome이 아니라 Runner의 fallback이다(DD-24). 지표 정의는 F09에 있다.
(영향: F03, F05, F07, F09)

**DD-07 충돌 우선순위 — 채택**
Tick `t`의 우선순위 = 전체 agent_id를 `(derive_seed(collision_seed, t, agent_id), agent_id)` 오름차순으로 정렬한 순서. 앞쪽이 높다. 상태나 실제 충돌 발생 여부와 무관하게 Tick마다 독립적으로 계산하고, Tick 기록에 남긴다.
이유: 하나의 RNG 스트림을 충돌이 날 때만 소비하면 결과가 과거 이력에 묶여 리플레이와 디버깅이 어려워진다. 정렬 키 방식은 셔플 없이 같은 성질을 얻는다. (영향: F05)

**DD-08 엔진 입력 계약 — 채택**
`step()`의 행동 맵은 정확히 ACTIVE Agent 집합을 키로 가져야 한다. 빠지거나 비활성 Agent가 들어 있으면 `ValueError`(프로그래밍 오류)다. 엔진은 항상 정렬된 agent_id 순서로 순회하므로 맵의 삽입 순서는 결과에 영향이 없다.
F05에서 더함: 이미 끝난 상태(`tick == max_ticks` 또는 ACTIVE 없음), `spec.agent_ids`와 Agent 구성이 다른 상태, ACTIVE Agent가 벽·맵 밖에 있거나 같은 칸에 겹친 상태도 `ValueError`다. F10 `verify_run`은 이 예외를 그 Tick의 불일치로 보고한다.
(영향: F05, F07, F10)

## 4. 관측

**DD-09 legal_actions — 채택**
Tick 시작 스냅샷 기준으로 정적 전제조건(DD-06의 Invalid 조건)을 통과하는 행동 전부. 순서는 `MOVE N, MOVE E, MOVE S, MOVE W, COLLECT, EXTRACT, WAIT`. 판정은 F03의 `precondition_failure()` 하나로 하고, 엔진은 월드 뷰로, 관측은 관측 뷰로 같은 함수를 호출한다.
보장: legal_actions 안의 행동은 `SUCCESS` 또는 `COLLISION_LOST`로만 끝나고, 밖의 행동은 Invalid Outcome으로 끝난다. 이 보장에는 `vision_radius >= 1`이 필요하다(인접 칸과 현재 칸이 항상 보여야 함).
(영향: F03, F04, F06)

**DD-10 관측 내용 — 채택**
- `self_state`: agent_id, position, energy, inventory
- `visible_tiles`: `|dx|+|dy| <= vision_radius`인 맵 안 칸 전부와 TileType. 탈출구는 여기서 `EXIT`로 보일 때만 알 수 있다.
- `visible_resources`: 보이는 칸의 (position, type, amount)
- `visible_agents`: 보이는 칸의 다른 ACTIVE Agent의 (agent_id, position)만. 자기 자신 제외.
- `public_rules`: width, height, max_ticks, max_energy, energy_per_tick, supply_gain, vision_radius, n_agents, 점수 가중치. 자원 총량, 탈출구 수, 시드는 넣지 않는다.
- 모든 목록은 `(y, x)` 순으로 정렬된 tuple, 모든 객체는 frozen dataclass.
- 관측은 `(WorldSpec, WorldState, agent_id, PublicRules)`의 순수 함수다(`PublicRules`는 시나리오 설정에서 만든 불변 값, F04). 그래서 관측을 기록하지 않은 실행도 저장된 상태에서 관측을 다시 계산해 보여 줄 수 있다.
- 직전 행동의 결과(`last_outcome`)는 MVP 관측에 넣지 않는다. 넣으려면 WorldState가 직전 결과를 들고 있어야 해서 위의 순수 함수 성질이 깨진다. 정책이 필요하면 자기가 낸 행동과 위치 변화를 스스로 기억한다. 재검토 시점: Phase 5(LLM 정책 입력 설계).
(영향: F04, F10, F11)

## 5. 결정론

**DD-11 자체 RNG — 채택**
엔진·시나리오·RandomPolicy는 표준 `random` 대신 `DeterministicRng`(blake2b 카운터 방식, `randbelow`는 거절 샘플링)를 쓴다.
이유: 표준 `random`은 `random()` 출력만 버전 간 재현을 보장하고 `shuffle`·`randrange` 등은 Python 버전에 따라 바뀔 수 있다. 이 Mac에는 3.14(시스템)와 3.13(pyenv)이 함께 있어 실제로 위험하다. (영향: F01, F02, F05, F06)

**DD-12 시드 파생 트리 — 채택**
CLI `--seed`가 루트 시드(0 이상 2^63 미만 정수)다.

| 용도 | 파생 |
|---|---|
| 탈출구 선택 | `derive_seed(root, "world", "exit")` |
| 자원 배치 | `derive_seed(root, "world", "resources")` |
| 충돌 우선순위 | `collision_seed = derive_seed(root, "collision")`, Tick·Agent별 키는 DD-07 |
| 정책 | `derive_seed(policy_root, "policy", agent_id)` → `reset(seed=...)`. `policy_root`는 `--policy-seed`(생략 시 루트 시드) |

`derive_seed`는 `b"mas-sandbox/seed/v1"` 접두어와 타입·길이를 붙인 인코딩을 blake2b로 해시해 63비트 정수를 만든다. `random.Random((seed, tick))`처럼 tuple을 시드로 쓰는 방식은 Python 3.11부터 오류이므로 이 함수만 쓴다.
해시 파생은 용도별 난수 흐름을 분리하기 위한 것이지 보안 장치가 아니다. 실험 시드는 0~수천 범위의 작은 정수라 공개된 생성기로 전부 대입하면 정책이 월드를 재현할 수 있다. 정보 격리는 DD-30의 코드 경계로 지킨다.
(영향: F01, F02, F05, F06, F07)

**DD-13 정규화 체크섬 — 채택**
- `static_hash` = 격자·규칙·`collision_seed`의 정규화 JSON에 대한 SHA-256. 초기 상태에 한 번 기록.
- Tick 체크섬 = `{"static": static_hash, "tick", "agents": [[id, x, y, energy, inventory, status] ...id순], "resources": [[x, y, type, amount] ...(y,x)순]}`의 정규화 JSON(`sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=True`)에 대한 SHA-256 hex.
- Enum은 `.name` 문자열, 좌표는 list로 직렬화한다(`str(Enum)` 출력은 Python 버전마다 다르고, tuple은 JSON 왕복 후 list가 되어 리플레이 체크섬이 어긋난다). 수량 0이 된 자원은 목록에 없다.
- 상태에는 float을 두지 않는다. 정규화 함수는 float을 만나면 예외를 낸다.
- run_id, 시각, latency, reason_summary, 관측은 체크섬에 넣지 않는다.
(영향: F01, F05, F08, F10)

**DD-14 순회 순서 — 채택**
코어와 정책은 Agent를 정렬된 agent_id 순서로, 칸을 `(y, x)` 순서로 순회하고, 결과에 영향을 주는 컬렉션은 정렬된 list/tuple로 만든다. `set`/`frozenset`은 포함 검사에만 쓰고 그 순회 순서가 출력·난수 선택에 닿지 않게 한다. 문자열 해시뿐 아니라 Enum 해시(멤버 이름 문자열에서 나옴)도 `PYTHONHASHSEED`에 따라 바뀌므로, Enum이나 Enum을 담은 dataclass의 집합도 같은 문제를 겪는다(비평 리뷰에서 Python 3.14.7로 재현: 같은 시드에서 `Random(1).choice(list(set_of_actions))` 결과가 `PYTHONHASHSEED`마다 달랐다).
검증: 서로 다른 `PYTHONHASHSEED`로 띄운 하위 프로세스 2개의 Tick별 체크섬 열이 같은지 테스트한다.
(영향: F01, F04, F05, F06, F07)

## 6. 시나리오

**DD-15 자원 수량 — 채택**
PLAN §6.1의 "보급품 8개, 수집품 12개"는 8칸·12칸, 칸마다 스택 1로 해석한다. 설정은 `supply_cells`, `supply_stack`, `loot_cells`, `loot_stack`으로 나눈다. 배치는 후보 칸을 `(y, x)`로 정렬한 뒤 DD-12 자원 시드로 섞고 SUPPLY를 먼저, LOOT를 다음으로 앞에서부터 가져간다. 스택이 0이 되면 자원을 제거한다.
(영향: F02, F05)

**DD-16 맵 파일 — 채택**
ASCII 텍스트. `#` WALL, `.` EMPTY, `E` 탈출구 후보, `1`~`9` 시작점(숫자 = 좌석). 맵 크기는 파일에서 정하고 설정에 중복으로 쓰지 않는다. 검증 항목은 F02에 있다. Agent ID는 좌석 번호로 `agent_01`, `agent_02`, … 이다.
(영향: F02)

**DD-17 탈출구 위치는 후보 중 시드로 선택 — 확인 필요**
맵에 탈출구 후보 `E`를 여러 개 두고 `exits.count`개(기본 1)를 DD-12 탈출구 시드로 고른다. 고르지 않은 후보는 EMPTY가 된다. 벽 배치는 고정이다.
이유: 탈출구가 매 에피소드 같은 자리면 정책이 위치를 하드코딩하거나 학습해 버려서 PLAN §5.7 "탈출구 위치는 직접 관측한 뒤에 알 수 있다"가 의미를 잃는다. PLAN §6.1 "고정 벽 배치, 탈출구 1개 이상"과는 충돌하지 않지만 해석을 넓힌 것이라 확인을 요청한다.
(영향: F02)

**DD-18 `policy_id`는 코어 상태 밖에 둔다 — PLAN 변경 (§5.2)**
`AgentState`는 agent_id, position, energy, inventory, status만 갖는다. agent_id → policy_id 매핑은 Runner와 manifest가 가진다.
이유: 코어가 정책 개념을 몰라도 되고, 관측 생성 실수로 다른 Agent의 정책이 새어 나갈 경로가 없어진다. (영향: F01, F07, F08)

**DD-19 설정 형식과 검증 — 채택 (PLAN §10의 Phase 0 결정)**
TOML을 표준 라이브러리 `tomllib`로 읽고, frozen dataclass와 수동 검증 함수로 확인한다. MVP 런타임 의존성은 0개(Viewer 제외)이고 CLI는 `argparse`를 쓴다. 알 수 없는 키는 전체 경로(`energy.maxx`)를 담은 오류, 범위 위반은 키·값·허용 범위를 담은 오류를 낸다. 우선순위는 기본값 < 설정 파일 < CLI 인자이고 최종 값은 manifest에 기록한다.
재검토 시점: Phase 5에서 LLM 설정이 커질 때 Pydantic 도입 여부를 다시 본다. (영향: F02, F07, F09)

## 7. 기록과 리플레이

**DD-20 events.jsonl은 Tick당 한 줄 — PLAN 변경 (§8.2 예시)**
한 줄에 Tick 하나의 모든 Agent 기록, 자원 변화, 우선순위, 그 Tick 이후의 정규화 상태(`state`), 체크섬이 들어간다. 줄 단위로 append하고 매 줄 flush한다. 관측은 `record_observations`가 참일 때만 넣는다(`run` 기본 참, `experiment` 기본 거짓). 필드 목록은 F08에 있다.
이유: Agent 단위 줄(PLAN §8.2 예시)이면 한 Tick이 중간에 잘린 상태를 감지하기 어렵다. 상태가 작아서(Agent 3, 자원 20 이하) 매 Tick 스냅샷 비용이 무시할 수준이다. (영향: F08, F10)

**DD-21 리플레이 두 방식 — PLAN 변경 (§8.3 "상태 변화 이벤트 반영")**
- 보기: 기록된 `state` 스냅샷을 그대로 재생한다. 엔진 버전이 바뀌어도 볼 수 있다.
- 검증: `initial_state.json`에서 출발해 기록된 `submitted_action`으로 `engine.step()`을 다시 실행하고 Tick마다 체크섬과 상태를 비교한다. 정책과 모델은 호출하지 않는다.
F10 구현에서 더한 것: 검증은 상태·체크섬에 더해 엔진이 정하는 나머지 필드(충돌 우선순위, Agent별 적용 행동·결과·전후 값, 자원 변화, 종료 여부·이유)도 비교한다. 상태가 같아도 결과(`outcome`)만 바꾼 기록, 실패한 행동을 WAIT으로 바꾼 기록을 잡기 위해서다. 비교는 JSON 타입까지 같아야 하고, 초기 상태(`static_hash`, 정규화 상태, 체크섬)는 Tick 0으로 따로 비교한다. 기록된 관측은 직전 상태로 다시 만든 관측과 비교하고(보기가 기록된 관측을 그대로 쓰므로), 끝난 실행의 `summary.json`(Agent 결과와 F09 지표)도 최종 상태와 events로 다시 계산해 비교한다(실험 집계가 summary를 읽으므로).
#43 수정에서 더한 것: Agent의 `policy_id`는 엔진이 정하지 않지만 manifest `lineup`을 기준으로 events 각 줄의 Agent 항목(그 Tick의 `agents` 불일치)과 summary의 Agent 항목(`summary.agents` 불일치)을 비교하고, 지표도 `lineup`의 `policy_id`로 다시 계산한다. 실험 집계(`summary_by_policy.csv`)가 summary의 `policy_id`로 정책을 나누므로, 검증을 통과한 기록이 다른 정책의 결과로 집계되면 안 되기 때문이다. 정책을 부르지 않으므로 세 파일의 정책 배치를 모두 같게 바꾼 기록은 막지 못한다.
(영향: F10, F11)

**DD-22 run_id와 디렉터리 — 채택**
단일 실행: `runs/<UTC YYYYMMDD-HHMMSS>_<scenario>_s<seed>/`. 이미 있으면 덮어쓰지 않고 오류(종료 코드 2)를 낸다. 실험: `runs/exp_<name>_<UTC 시각>/episodes/<lineup_id>-r<rotation>-s<seed>/`이고 실험 디렉터리가 이미 있으면 같은 오류다. 시각이 초 단위라서 같은 실행을 연달아 하는 테스트는 `--out`을 서로 다르게 주거나 `make_run_id(now=...)`에 시각을 주입한다.
F09 구현에서 더한 것: 실험도 `ExperimentRun.start()`(실험 디렉터리와 manifest 생성)를 실행과 따로 불러 `FileExistsError`만 종료 코드 2로 가른다. 에피소드 디렉터리는 갓 만든 실험 디렉터리 아래라 충돌하지 않는다. lineup id는 대소문자를 무시하고 중복을 막는다(macOS 기본 파일 시스템은 `RRR`과 `rrr`을 같은 디렉터리로 본다). 시드는 연속 범위라 겹치지 않고, 회전은 같은 배치를 하나만 남긴다. 실험 이름과 lineup id는 64자 이하라 디렉터리 이름이 파일 이름 한도에 닿지 않는다.
F08 구현에서 더한 것: 디렉터리는 Runner의 `on_start`에서 만들지만, CLI는 Tick을 진행하기 전에 `EpisodeRunner.start()`를 따로 불러 `FileExistsError`만 종료 코드 2로 바꾼다. 그 밖의 시작 실패(권한, `--out`이 파일 등)는 실행 실패와 같은 1이다. 입력 오류(정책 수·설정 등)는 Runner를 만드는 단계에서 끝나 디렉터리가 생기지 않는다. 시작하지 못한 기록기는 `on_error`를 받지 않으므로(F07 리스너 계약) 이미 있던 디렉터리의 내용은 바뀌지 않는다. run_id의 시나리오 이름은 `[a-z0-9_]+`만 받는다(경로 구분자가 디렉터리 이름에 들어가지 않게).
(영향: F08, F09)

**DD-23 손상된 로그 — 채택**
`manifest.json`·`initial_state.json`·`events.jsonl` 누락, `schema_version` 불일치, 중간 줄 JSON 오류, Tick 번호 불연속은 `RunLogError`(파일·줄·이유)다. 마지막 줄만 잘린 경우는 "중단된 실행, 마지막 정상 tick=N" 오류이며 `--allow-partial`을 주면 N까지 읽는다. `summary.json`은 중단된 실행이면 없을 수 있으므로 누락을 허용하고 `None`으로 둔다.
F10 구현에서 더한 것: "잘린 줄"은 줄바꿈 없이 끝난 마지막 조각이다. 줄바꿈까지 쓴 줄의 JSON이 깨졌으면 마지막 줄이라도 손상이다. manifest status가 `running`인 기록(줄은 모두 완전하지만 끝맺지 못한 실행, F08 알려진 문제)도 중단된 실행으로 같은 규칙을 따른다. `completed`·`failed`인 기록은 summary가 같은 status로 있어야 하고 줄 수가 `ticks_run`·`last_tick`과 같아야 한다. 읽기는 형식만 보고(키·타입, 표준 JSON, 줄 수의 일관성) 체크섬·`static_hash`는 계산하지 않는다. 엔진 규칙이 바뀐 뒤에도 재생(DD-21 "보기")이 되게 하려는 것이다. 엔진 입력(`spec`·`rules`·`public_rules`·`state`)은 키가 정확히 같아야 하고, 파일 최상위의 모르는 키는 받는다. 세부는 F10 문서 "읽기 규칙".
#43 수정에서 더한 것: manifest `lineup`은 검증의 정책 배치 기준이라 읽을 때 형식을 본다. `agent_id`·`policy_id` 문자열을 가진 객체의 배열이고 agent_id 목록이 `spec.agent_ids`(순서 포함)와 같아야 하며, 틀리면 `RunLogError`(manifest.json)다. 항목의 다른 키(`policy_version`, `params`)는 보지 않는다. 그래서 `replay --view`도 lineup이 깨진 기록은 읽지 않는다(종료 코드 2).
(영향: F10)

## 8. 정책과 Runner

**DD-24 PolicyDecision과 fallback — 채택**
Runner는 `decide()`가 `Exception`을 던지면 `POLICY_ERROR`, `PolicyDecision`이 아니거나 `action`이 `Action`이 아니면 `BAD_RETURN`으로 기록하고 `WAIT`을 제출한다. `KeyboardInterrupt` 같은 `BaseException`은 잡지 않는다. `reason_summary`는 200자로 자른다. fallback 정책 선택(Greedy 등)은 Phase 5에서 설정으로 추가한다.
F07 구현에서 더한 것: 실행 기록(F08)에서 깨질 값은 기록 단계 전에 Runner에서 `BAD_RETURN`으로 거른다. ① `reason_summary`가 `str`·`None`이 아님 ② `metadata`가 `check_metadata()`(키 `str`, 값 `str`·`int`·`bool`, int는 -2^63 이상 2^63 미만)를 통과하지 못함. `PolicyDecision` 생성자도 같은 검사를 하지만 정책이 그 뒤에 dict를 고칠 수 있어 Runner가 다시 본다 ③ `object.__setattr__` 등으로 생성자 검사를 건너뛴 `Action`(Runner가 `Action(type, direction)`으로 다시 만들어 검사) ④ 반환값을 검사하다 정책 객체가 낸 그 밖의 예외. fallback이면 기록의 `requested`·`reason_summary`는 `None`, `metadata`는 빈 dict다. `Fallback.detail`(예외 타입과 메시지, 또는 반환값 설명)은 200자로 자르고 기본 repr의 메모리 주소(` at 0x…`)를 지운다(실행마다 달라 기록이 재현되지 않으므로). 메시지·`repr`을 만드는 코드가 예외를 내도 에피소드는 멈추지 않는다. 판단 시간(DD-26)은 `decide()` 호출만 재고 반환값 검사는 넣지 않는다.
(영향: F06, F07, F09)

**DD-25 Greedy 경로와 동점 처리 — 채택**
"알려진 통과 가능 칸" = 보이는 칸 중 EMPTY·EXIT이면서 다른 Agent가 서 있지 않은 칸. BFS는 4방향, DD-01 순서로 확장하고 먼저 발견한 부모를 유지한다. 같은 거리의 목표가 여러 개면 `(거리, y, x)`가 가장 작은 것을 고른다. 임계값(30, 3, 20)은 정책 파라미터이고 manifest에 기록한다.
(영향: F06)

**DD-30 정책 격리는 코드 경계로 강제 — 채택**
- `mas_sandbox.policies`는 `core.models`(Enum, Position), `core.actions`, `core.observation`, `core.rng`와 표준 라이브러리만 import한다. `core.engine`, `core.resolver`, `scenarios`, `runner`, `telemetry`를 import하지 않는다. AST로 import를 검사하는 테스트로 확인한다.
- 정책 상태는 인스턴스 속성에만 둔다. 클래스·모듈 수준 가변 상태와 전역 `random` 모듈 함수 호출(`random.seed`, `random.choice` 등)을 쓰지 않고, 인스턴스별 `DeterministicRng`를 쓴다. 두 인스턴스가 상태를 공유하지 않는지 테스트한다.
이유: 시드 파생만으로는 격리가 되지 않는다(DD-12). 정책 사이 공유 상태는 E05의 "메시지 OFF" 조건을 무효로 만드는 숨은 통신 채널이 되고, 전역 난수는 정책 호출 순서에 따라 결과를 바꾼다.
(영향: F06, F13~F16)

**DD-26 정책 시간 제한 — 채택**
MVP에서는 `time.perf_counter_ns()`로 판단 시간만 잰다. 동기 Python 정책을 강제로 끊지 않는다. timeout은 Phase 5 LLM 어댑터에서 도입한다.
(영향: F07)

**DD-29 좌석 교대 — 채택**
lineup `(p1, …, pn)`의 회전 `r`에서 좌석 `i`(0부터)는 `lineup[(i + r) % n]`을 받는다. `r = 0..n-1` 중 같은 배치는 하나만 남긴다(RRR은 1개, RGG는 3개). 같은 시드의 모든 회전을 한 묶음으로 실행한다.
F09 구현: 에피소드 순서는 lineup → 시드 → 회전이다. 디렉터리와 CSV의 `rotation`은 이 `r`이고, `agents.csv`의 `seat`는 1부터 센다(`agent_01`이 좌석 1, DD-16).
(영향: F09, F12)

## 9. 환경과 도구

**DD-27 Python 버전과 패키지 관리자 — 확인 필요**
2026-12-15 확인한 상태: `python3`는 3.14.7, Homebrew `/opt/homebrew/bin/python3.12`는 3.12.14, pyenv에는 3.11.9·3.13.15, `uv`는 PATH·`~/.local/bin`·`/opt/homebrew/bin` 어디에도 없음.
- PLAN §10대로 3.12를 기준으로 한다. `requires-python = ">=3.12"`, 개발 인터프리터는 `/opt/homebrew/bin/python3.12`. 재현 보장 범위는 "같은 Python minor 버전"으로 두고 manifest에 Python 버전을 기록한다(DD-11 덕분에 버전이 달라도 결과가 같을 가능성이 높지만 보장하지는 않는다).
- 패키지 관리는 PLAN대로 uv. 기본안은 사용자가 uv를 직접 설치하는 것(예: `brew install uv`). 설치되지 않은 채 무인으로 진행해야 하면 `~/projects/CLAUDE.md`의 전역 설치 금지에 따라 `python3.12 -m venv .tools && .tools/bin/pip install uv`로 프로젝트 안에 설치해 `.tools/bin/uv`를 쓰고(`.tools/`는 `.gitignore`), uv가 관리하는 `.venv`와 섞지 않는다.
- uv가 Python을 프로젝트 밖으로 내려받지 않도록 로컬 3.12를 명시한다. 2026-12-15 uv 공식 문서(docs.astral.sh/uv: CLI reference, Python versions, settings)로 확인한 옵션은 아래와 같다. 어느 방식을 썼는지 PROGRESS.md에 기록한다.
  - 인터프리터 지정: `--python /opt/homebrew/bin/python3.12`. uv는 실행 파일 경로를 요청으로 받는다. `uv init`에 붙이면 `requires-python`이 3.12 기준으로 잡힌다. `.venv`를 처음 만드는 `uv sync`에 붙이면, 이후 `uv run`은 그 `.venv`를 다시 쓴다. 지정하지 않으면 uv는 PATH에서 찾은 호환 인터프리터를 쓰므로, 이 Mac에서는 `python3`(3.14.7)가 잡힐 수 있다.
  - 다운로드 차단: uv 명령마다 `--no-python-downloads`를 붙이거나, 환경 변수 `UV_PYTHON_DOWNLOADS=never`를 쓴다. `pyproject.toml`의 `[tool.uv] python-downloads = "never"`는 쓰지 않는다. 저장소에 들어가면 3.12가 없는 다른 사용자 환경에서도 내려받기가 막히기 때문이다.
  - `.python-version`은 만들지 않는다(`uv init --no-pin-python`). 이 Mac의 pyenv도 같은 파일을 읽는데 pyenv에는 3.12가 없다. 그래서 이 파일이 있으면 저장소 안에서 `pyenv version`이 "version `3.12' is not installed" 오류를 낸다(2026-12-15 임시 폴더에서 재현). 3.12 고정은 첫 `uv sync`의 `--python`으로 대신한다.
(영향: F00)

**DD-28 Viewer 구조 — 채택**
Viewer는 Pygame을 모르는 `ViewerController`와 그리기만 하는 렌더러로 나눈다. 컨트롤러는 Runner의 `step()`이나 기록 재생을 호출할 뿐 규칙을 구현하지 않는다. Tick 진행은 경과 시간 누적기로 하며 속도는 진행 빈도만 바꾼다. `pygame`과 `pygame-ce` 중 개발 Python에서 설치·동작하는 쪽을 F11 1단계에서 확인해 이 항목에 결과를 적는다.
F11 라이브러리 확인(2026-12-16): `pygame-ce` 2.5.8(SDL 2.32.10)을 쓴다. 개발 Python 3.12.14에서 `pygame` 2.6.1(SDL 2.28.4)과 `pygame-ce` 2.5.8을 각각 임시 venv에 설치해 창 열기(dummy 드라이버)·사각형·다각형·글꼴·키 이벤트 예제가 둘 다 돌았다. 갈린 곳은 PATH의 Python 3.14.7이다. `pygame` 2.6.1은 cp314 휠이 없어 소스 빌드가 필요하고(DD-11의 교차 버전 확인이 깨진다), `pygame-ce`는 휠이 있어 같은 예제가 돈다. 둘 다 `import pygame`이라 함께 설치하면 충돌하므로 하나만 쓴다. `[project.optional-dependencies] viewer`와 개발 그룹에 `pygame-ce>=2.5.8`을 넣고 `uv.lock`에 2.5.8로 고정했다. API는 pygame-ce 2.5.8 공식 문서로 확인했다.
F11 구현에서 더한 것:
- `run --view`는 실행 기록을 남기지 않는다. reset이 같은 설정·시드로 Runner를 새로 만들기 때문에 기록 하나가 화면에서 본 실행과 맞지 않게 되고, 창을 중간에 닫으면 끝맺지 못한 기록(`running`)이 남는다. 기록하면서 보려면 `run` 뒤 `replay RUN_DIR --view`다. `--out`·`--record-observations`를 함께 주면 무시하지 않고 종료 코드 2로 거절한다. 화면의 실행이 Headless와 같다는 것은 T-F11-01이 보증한다.
- `replay --view`는 검증하지 않는다(DD-21 "보기"). 검증에 실패하는 기록, 규칙이 바뀐 옛 기록도 재생된다.
- 프레임 k(Tick k를 처리한 뒤 상태)에서 보여 주는 관측은 Tick k에 결정하며 받은 관측(프레임 k-1 상태로 만든 것, DD-02)이다. 프레임 0은 Tick 1의 관측, Tick을 ACTIVE로 시작하지 않은 Agent는 마지막으로 받은 관측이다. 재생은 기록된 관측을 먼저 쓰고, 없거나 형식이 틀리면(좌표가 격자 밖, tick·agent_id가 다름, 자기 위치가 그 Tick 시작 상태와 다름 포함) `observation_at()`으로 다시 계산하며, 그것도 안 되면 그 Agent의 관측을 비운다. 관측 모드(`V`)는 이 관측을 그린다(Agent는 Tick 시작 위치, 패널 관측 줄에 관측 위치를 쓴다). 전체 보기의 시야 마름모는 프레임 k 상태로 만든 Tick k+1의 관측(`ViewFrame.next_visions`)을 칠해 중심이 그려진 Agent 위치와 같다. 재생에서는 다음 프레임의 관측(기록 또는 `observation_at()`)과 같은 값이고, 기록된 다음 Tick이 없는 프레임(중단된 기록의 마지막)만 그 상태로 `build_observation()`한다. 끝난 에피소드의 마지막 프레임에는 ACTIVE Agent가 없어 비어 있다. Tick k 관측으로 칠하면 이동한 Agent와 마름모가 한 칸 어긋났다(시드 42 RGG 재생에서 ACTIVE Agent-프레임 360개 중 314개, PR #42 리뷰). 다음 관측은 지금 ACTIVE인 Agent에만 있어, 소진·탈출한 Agent의 마지막 관측은 관측 모드에서만 보인다.
- 재생 속도는 1·2·5·10·30 Tick/초(기본 5)다. `update()` 한 번에 따라잡는 Tick은 1초 분량(`speed`개)까지이고 나머지 시간은 버린다(창을 끌어 루프가 멈췄다 돌아와도 수백 Tick이 한꺼번에 넘어가지 않게). 멈춘 동안의 시간은 따라잡지 않는다. `step()`은 재생을 멈추고 한 Tick 나아가고, `reset()`은 멈추고 Tick 0으로 돌아가며 선택 Agent·관측 모드·속도는 그대로 둔다.
- 화면 글자는 ASCII만 쓴다. Pygame 기본 글꼴에 한글이 없어 기록에서 온 ASCII 밖 글자는 `\uXXXX`로 보인다.
(영향: F11)
