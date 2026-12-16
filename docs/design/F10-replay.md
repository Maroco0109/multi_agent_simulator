# F10 — 리플레이와 체크섬 검증

Phase 3 · 의존: F08 · PLAN §3.3, §8.3

## 목적

저장된 실행을 정책·모델 호출 없이 읽어 들이고, 엔진을 다시 돌려 Tick별 체크섬이 원본과 같은지 검증한다. 손상되거나 버전이 다른 기록은 이유를 밝힌 오류로 처리한다.

## 범위

포함
- `telemetry/replay.py`: `load_run()`, `verify_run()`, `iter_frames()`, `RunLogError`
- `cli.py`의 `replay` 하위 명령(검증)

범위 밖
- 화면 재생 → F11(`replay --view`). 여기서는 `iter_frames()`로 재생 데이터만 제공한다.
- 이전 `schema_version` 변환기 → 스키마가 처음 바뀔 때

## 구현 단계

1. `load_run(run_dir, allow_partial=False)`: 파일을 읽고 DD-23 규칙으로 검증한다. `summary.json`은 중단 실행이면 없을 수 있어 없으면 `None`이고, `failed`여도 읽는다. → 완료: T-F10-03~T-F10-06 통과.
2. `verify_run(run)`: `initial_state.json`의 `spec`·`state`로 시작해 각 줄의 `submitted_action`으로 `engine.step()`을 호출하고, 결과 상태의 정규화 dict와 체크섬을 그 줄의 `state`·`checksum`과 비교한다. 첫 불일치에서 멈추고 Tick 번호와 다른 필드를 보고한다(DD-21). → 완료: T-F10-01, T-F10-02 통과.
3. `iter_frames(run)`: Tick 0부터 기록된 상태 스냅샷과 그 Tick의 Agent 기록을 차례로 돌려준다. 프레임 k의 `state`는 Tick k를 처리한 **뒤**의 상태이고, Tick k에 Agent가 본 관측은 그 **앞** 상태(프레임 k-1의 `state`)로 만든 것이다(DD-02). 그래서 관측이 기록되지 않았을 때는 `build_observation(spec, frames[k-1].state, agent_id, public_rules)`로 다시 계산하며, `public_rules`는 `initial_state.json`의 기록을 쓴다(DD-10). → 완료: T-F10-07 통과.
4. `replay` CLI: `replay <run_dir> [--allow-partial]`. 검증 결과를 출력하고 종료 코드는 일치 0, 불일치 1, 읽기 오류 2. manifest의 `engine_version`이 현재 버전과 다르면 경고를 출력한 뒤 검증을 계속한다. → 완료: T-F10-08 통과.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F10-01 | 정상 검증 | F08로 기록한 시드 42 실행 → `ok=True`, `ticks_checked == ticks_run`. 검증 중 `make_policy`를 예외가 나게 바꿔도 통과(정책 미호출 증명) |
| T-F10-02 | 변조 감지 | 7번째 줄 `state`의 에너지 1 변경 → `first_mismatch == 7`. Tick 3에서 `SUCCESS`였던 MOVE의 `submitted_action`을 WAIT으로 변경 → `first_mismatch == 3` |
| T-F10-03 | 스키마 불일치 | `schema_version: 2` → 기대값·실제값을 담은 `RunLogError` |
| T-F10-04 | 잘린 마지막 줄 | 마지막 줄을 절반 자름 → "마지막 정상 tick=N-1" 오류. `allow_partial=True` → N-1 Tick까지 읽고 `partial=True` |
| T-F10-05 | 중간 손상 | 중간 줄 JSON 깨짐 → 파일·줄 번호를 담은 오류(`allow_partial`로도 허용 안 함) |
| T-F10-06 | 구조 오류 | `initial_state.json` 없음 / Tick 번호 건너뜀(1, 2, 4) → 각각 원인을 담은 오류 |
| T-F10-07 | 재생 데이터 | `iter_frames`의 상태 열이 events의 `state` 열과 같음. `record_observations` 참으로 기록한 실행에서, k번째 줄의 기록된 관측이 프레임 k-1 상태로 다시 계산한 관측과 같음 |
| T-F10-08 | CLI | 정상 0, 변조 1, 없는 디렉터리 2 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 3의 "기록 기반 리플레이 및 체크섬 검증", §14.2 "리플레이 최종 상태 및 Tick별 체크섬 일치", "손상되거나 버전이 다른 리플레이 파일 처리"를 체크한다.

## 인터페이스 (구현됨)

초안과 달라진 점: `RecordedRun`에 `run_dir`, `public_rules`(관측 재계산용, DD-10), `initial`(`initial_state.json` 전체, 검증용), `states`(각 줄 `state`를 읽은 `WorldState`)를 더했다. `VerifyReport`에 `fields`(첫 불일치 Tick에서 다른 최상위 필드 이름)를, `ReplayFrame`에 `observations`(기록된 관측, 없으면 `None`)를 더했다. 관측을 다시 계산하는 `observation_at()`을 더했다(3단계의 프레임 k-1 규칙을 한곳에 둔다). `telemetry/schema.py`에서 엔진이 정하는 Agent 필드를 `record_to_dict()`·`ENGINE_AGENT_KEYS`로 떼어 냈다(기록 바이트는 그대로).

```python
# telemetry/replay.py
class RunLogError(Exception):
    def __init__(self, path: Path, line: int | None, reason: str) -> None: ...  # str: "<path>[:<line>]: <reason>"
    path: Path; line: int | None; reason: str

@dataclass(frozen=True)
class RecordedRun:
    run_dir: Path
    manifest: Mapping[str, object]
    policies: Mapping[str, str]                 # manifest lineup의 agent_id → policy_id(#43)
    spec: WorldSpec
    public_rules: PublicRules
    initial_state: WorldState
    initial: Mapping[str, object]               # initial_state.json 전체
    ticks: tuple[Mapping[str, object], ...]     # ticks[k-1] = events k번째 줄
    states: tuple[WorldState, ...]              # states[k-1] = 그 줄의 state
    summary: Mapping[str, object] | None
    partial: bool

@dataclass(frozen=True)
class VerifyReport:
    ok: bool
    ticks_checked: int            # 일치를 확인한 Tick 수. 불일치면 first_mismatch - 1
    first_mismatch: int | None    # 0이면 초기 상태부터 다르다. ok=False인데 None이면 summary만 다르다
    detail: str | None            # "tick 7 state.agents[0][3]: 기록 94, 재실행 93"
    fields: tuple[str, ...] = ()  # 예: ("state", "checksum", "agents")

@dataclass(frozen=True)
class ReplayFrame:
    tick: int
    state: WorldState
    records: tuple[Mapping[str, object], ...]   # tick 0이면 빈 tuple
    observations: Mapping[str, object] | None   # 기록된 관측(record_observations일 때만)

def load_run(run_dir: Path, *, allow_partial: bool = False) -> RecordedRun: ...
def verify_run(run: RecordedRun) -> VerifyReport: ...
def iter_frames(run: RecordedRun) -> Iterator[ReplayFrame]: ...
def observation_at(run: RecordedRun, tick: int, agent_id: str) -> Observation: ...  # 프레임 tick-1 상태로

# telemetry/schema.py
ENGINE_AGENT_KEYS: tuple[str, ...]   # agent_id, submitted_action, applied_action, outcome, 전후 위치·에너지·인벤토리, status_after, collected
def record_to_dict(record: AgentTickRecord) -> dict[str, JsonValue]: ...
def resource_change_to_dict(change: ResourceChange) -> dict[str, JsonValue]: ...
```

읽기 규칙(F10 구현, DD-23):
- 읽기(`load_run`)는 형식만 본다. 체크섬·`static_hash` 계산과 상태 전이는 하지 않아서, 엔진 규칙이 바뀐 뒤에도 옛 기록을 읽어 재생할 수 있다. 엔진 결과와 맞는지는 모두 검증(`verify_run`)의 일이다.
- JSON은 표준만 받는다. 중복 키, `NaN`·`Infinity`, UTF-8이 아닌 바이트는 손상이다(기록기는 셋 다 쓰지 않는다).
- 파일 최상위(manifest, 초기 상태, events 줄, summary)는 필요한 키만 확인하고 모르는 키는 받는다(F09의 `metrics`처럼 버전을 올리지 않고 더한 키). 엔진 입력이 되는 `spec`·`spec.rules`·`public_rules`·`state`는 키 집합이 정확히 같아야 하고, 정수 칸에 `true`·`1.0`이 오면 거절한다. `public_rules`는 `public_rules_from(spec, ...)`과 같아야 한다.
- events 한 줄에서 확인하는 것: `schema_version`, `tick` = 줄 번호, `priority`(문자열 배열), `agents`(객체 배열, `agent_id` 중복 없음, `submitted_action`은 `Action.from_dict()` 통과), `resource_changes`(배열), `state`(위 규칙, `state.tick` = 줄의 tick, Agent 구성 = `spec.agent_ids`), `checksum`(문자열), `terminated`(bool), `termination_reason`(문자열 또는 null), `observations`(있으면 객체). 종료된 줄 뒤에 줄이 더 있으면 오류다. 나머지 Agent 필드의 값은 검증이 비교한다.
- 잘림: 줄바꿈 없이 끝난 마지막 조각을 "잘린 줄"로 본다(기록기는 `줄 + "\n"`을 한 번에 쓰고 flush한다). 줄바꿈까지 쓴 줄의 JSON이 깨졌으면 마지막 줄이라도 손상이다.
- 중단된 실행 = 마지막 줄이 잘렸거나 manifest status가 `running`. `allow_partial` 없이는 `"중단된 실행, 마지막 정상 tick=N (...)"` 오류, 있으면 완전한 N줄까지 읽고 `partial=True`다. summary는 있으면 읽은 그대로 둔다(일관성 검사는 하지 않는다).
- 끝난 실행: `completed`면 summary도 `completed`이고 `ticks_run` = 줄 수, `final_checksum`·`termination_reason` = 마지막 줄의 값, 마지막 줄 `terminated` = true. `failed`면 summary도 `failed`이고 `last_tick` = 줄 수. 실패한 실행도 `allow_partial` 없이 읽는다. 끝난 실행의 줄 수가 이미 summary와 맞는데 뒤에 줄바꿈 없는 조각이 있으면 쓰다 멈춘 줄이 아니라 나중에 붙은 손상이다(`allow_partial`로도 넘어가지 않는다).
- 파일·디렉터리는 읽기 전에 `stat`으로 종류를 본다. "없음" 말고 다른 OS 오류(권한, 너무 긴 이름)도 `RunLogError`이고, 일반 파일이 아니면(디렉터리, FIFO) 열지 않고 거절한다. FIFO를 열면 쓰는 쪽이 생길 때까지 멈춘다.
- manifest `lineup`(#43): `agent_id`·`policy_id` 문자열을 가진 객체의 배열이고 agent_id 목록이 `spec.agent_ids`와 순서까지 같아야 한다(기록기가 그 순서로 쓴다). 검증의 정책 배치 기준이라 틀리면 `RunLogError`(manifest.json)다. 항목의 다른 키(`policy_version`, `params`)는 보지 않는다. 읽은 값은 `RecordedRun.policies`다.
- Agent·자원 좌표는 격자 안이어야 한다. 격자로 정해지는 불변식이라 읽을 때 보고, 재생(`observation_at`)이 격자 밖 좌표로 `IndexError`를 내지 않게 한다. 벽 위·겹침 같은 상태 규칙은 검증(엔진 입력 계약)이 본다.

검증 규칙(F10 구현, DD-21):
- 초기 상태(첫 불일치 0): spec으로 계산한 `static_hash`, 초기 상태의 정규화 dict, 체크섬을 `initial_state.json`과 비교한다.
- Tick k: 직전 상태와 k번째 줄의 `submitted_action`으로 `engine.step()`을 부르고 `state`, `checksum`, `priority`, `agents`(`ENGINE_AGENT_KEYS`와 `policy_id`), `resource_changes`, `terminated`, `termination_reason`을 이 순서로 비교한다. Agent 항목의 `policy_id`는 manifest `lineup`의 값과 같아야 한다(#43). 관측이 기록되어 있으면 직전 상태로 `build_all()`한 관측의 `to_dict()`와 `observations`도 비교한다(관측은 상태의 순수 함수이고, 기록된 관측이 F11 재생에 그대로 쓰이므로). 나머지 정책·Runner가 정하는 필드(`requested_action`, `fallback`, `reason_summary`, `metadata`, `latency_ns`)는 다시 만들 수 없어 Tick 비교에 넣지 않는다.
- summary(첫 불일치 `None`, 필드 이름에 `summary.` 접두어): 끝까지 기록된 `completed` 실행이면 다시 돌린 최종 상태로 Agent 결과(`policy_id` = manifest `lineup`의 값, `status`, `inventory`, `score` = Runner와 같은 `resource_race.score()`와 `public_rules`의 가중치, `survival_ticks` = 기록된 결정 수)와 `termination_reason`·`ticks_run`·`final_checksum`을 만들어 비교한다. `metrics`가 있으면 events와 위 Agent 결과(`lineup`의 `policy_id` 포함)로 `compute_metrics()`를 다시 불러 비교한다(F12 집계가 summary를 읽으므로). 지표를 다시 계산할 수 없으면(지표에 쓰는 정책 쪽 필드가 깨짐: `latency_ns`가 정수가 아니면 `ValueError`, 평균이 float 범위를 넘으면 `OverflowError`, #44) traceback 대신 `summary.metrics` 불일치("지표를 다시 계산할 수 없다")다. 실패·중단된 실행은 이 단계가 없다.
- 비교는 JSON 값으로 하되 타입까지 같아야 한다(파이썬에서는 `0 == 0.0 == False`). 기록에만 있는 키(예: WAIT의 `direction`)도 불일치다.
- 엔진이 기록된 행동을 받지 않으면(`ValueError`·`TypeError`, ACTIVE Agent의 기록 누락 등 DD-08 위반) 그 Tick의 `agents` 불일치로, 관측을 다시 만들 수 없으면(시야 반경 0) `observations` 불일치로 보고한다. 그 밖의 예외(엔진 자체 버그)는 그대로 낸다.
- 기록에서 온 키·문자열은 짝 없는 서로게이트를 담을 수 있다. 비교 경로의 키는 평범한 ASCII가 아니면 repr로 쓰고, CLI는 출력 전에 이스케이프한다.
- 불일치 메시지(#43·#44 리뷰 반영): `policy_id` 차이는 기대값의 출처를 `재실행` 대신 `manifest lineup`으로 쓴다(`tick 1 agents[0].policy_id: 기록 'random', manifest lineup 'greedy'`). 메시지의 값은 잘라 쓰고, 다시 계산한 값이 파이썬의 정수 문자열 한도(4300자리)를 넘으면 값 대신 `<int: 4300자리가 넘는 정수가 있어 표시하지 않는다>`를 쓴다(점수 = 가중치 × 인벤토리라 4300자리 가중치로 넘을 수 있다). 엔진·지표 예외 설명은 200자에서 자른다(지표 함수가 틀린 값의 repr을 통째로 넣는다).
- CLI `replay RUN_DIR [--allow-partial]`: 일치 0, 불일치 1, 읽기 오류 2(stderr). manifest `engine_version`이 현재와 다르면 stderr에 경고하고 계속한다.

## 위험·미결정

- 엔진 규칙을 고치면 이전 기록의 검증은 실패하는 것이 정상이다. 보기(F11)는 스냅샷을 쓰므로 계속 동작한다(충돌 우선순위 규칙을 바꾼 테스트로 확인). 규칙 변경 PR에는 "이전 기록 검증 불가"를 적는다.
- 검증은 기록이 엔진과 맞는지만 본다. 기록 전체를 일관되게 다시 만든 위조(엔진으로 새로 돌린 기록)는 막지 못한다. 서명·해시 체인은 범위 밖이다.
- manifest(시드, 정책 배치, 시나리오 설정)와 초기 상태의 연결은 보지 않는다. manifest의 `seed`를 바꿔도 통과한다. 확인하려면 manifest 설정과 맵 파일로 월드를 다시 만들어 `initial_state.json`과 비교해야 한다(맵 파일을 `map_sha256`으로 찾는 일 포함). 필요해지면 따로 기능으로 둔다.
- `RecordedRun`의 dict는 파일에서 읽은 그대로라 바꿀 수 있다. 읽기 전용으로 감싸지 않았다(재생·검증 코드는 바꾸지 않는다).
