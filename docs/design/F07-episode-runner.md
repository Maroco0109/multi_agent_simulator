# F07 — 에피소드 Runner와 `run` 명령

Phase 2 · 의존: F02, F05, F06 · PLAN §3.1, §5.5, §12

## 목적

시나리오·시드·좌석별 정책을 받아 관측 생성 → 정책 호출 → 엔진 진행을 반복하는 Runner와, 이를 실행하는 `run` CLI 명령을 만든다. Viewer(F11)와 기록기(F08)는 이 Runner의 `step()`과 리스너만 사용한다.

## 범위

포함
- `runner/episode.py`: `EpisodeRunner`, `TickFrame`, `AgentDecisionRecord`, `Fallback`, `EpisodeResult`, `TickListener` Protocol
- 정책 fallback(DD-24), 판단 시간 측정(DD-26)
- `cli.py`의 `run` 하위 명령(headless)

범위 밖
- 파일 기록 → F08(리스너로 붙는다). F08 전까지 `run`은 화면 출력만 한다.
- `--view` → F11
- fallback 정책 선택, timeout → Phase 5

## 구현 단계

1. 준비: `generate_world(scenario, seed)`(맵은 `ScenarioConfig.parsed_map`), 좌석 `i`(1부터)에 `agent_0i`, `lineup[i-1]`로 정책 생성, `reset(agent_id, seed=derive_seed(policy_root, "policy", agent_id))`, `PublicRules` 생성. → 완료: `EpisodeRunner(...).state.tick == 0`.
2. `step()`: ① `build_all(spec, state, public_rules)`로 모든 ACTIVE Agent의 관측을 먼저 전부 만든다 ② 정렬된 agent_id 순으로 `decide()` 호출, `perf_counter_ns`로 시간 측정, 예외·잘못된 반환은 DD-24대로 `WAIT` ③ `engine.step()` ④ `TickFrame`을 리스너에 전달 ⑤ 상태 갱신. 종료 후 `step()`을 부르면 `RuntimeError`. → 완료: T-F07-01~T-F07-03 통과.
3. `run()`: 종료까지 `step()`을 반복하고 `EpisodeResult`(Agent별 최종 상태·점수, 종료 이유, 최종 체크섬)를 돌려준다. 엔진 예외는 리스너의 `on_error`에 알린 뒤 다시 던진다. → 완료: T-F07-04, T-F07-05 통과.
4. `run` CLI: 인자 해석·검증 후 Runner 실행, 요약 표 출력. → 완료: T-F07-06, T-F07-07 통과.
5. 성능 확인: 3 Agent·200 Tick headless 실행 시간을 재서 PROGRESS.md에 적는다. → 완료: T-F07-08 통과, 측정값 기록.

## `run` 명령

```bash
uv run python -m mas_sandbox run --scenario resource_race --seed 42 \
    --policies random,greedy,greedy [--policy-seed N] [--config PATH] \
    [--max-ticks N] [--headless]
```

- `--scenario ID`는 `configs/<ID>.toml`을 뜻하고, `--config`를 주면 그 파일을 쓴다.
- `--scenario ID`의 `configs/`는 현재 디렉터리 기준이다. ID는 `configs/*.toml`의 실제 파일 이름과 정확히 같아야 한다(`../x` 같은 경로, macOS에서 대소문자만 다른 이름을 막는다). `--config`와 함께 주면 설정의 `scenario.name`이 ID와 같아야 한다.
- `--headless`는 PLAN §12 명령과의 호환용이다. F11 전까지 `run`은 항상 headless다.
- 시드와 `--max-ticks`는 ASCII 십진 숫자 19자리 이하만 받는다(`int()`가 받는 `+1`, `1_0`, 공백, 전각 숫자는 거절). 준비 코드의 그 밖의 예외와 실행 중 예외(정책의 `SystemExit` 포함)는 종료 코드 1이고, 실행 중이면 마지막으로 끝난 Tick을 알린다.
- 입력 오류(알 수 없는 시나리오·정책, 정책 수 ≠ `scenario.agents`, 정수가 아니거나 범위 밖인 시드, 설정 오류)는 종료 코드 2(F00 CLI 규약).
- 출력: Agent별 `agent_id, policy, status, inventory, score`, 종료 이유, Tick 수, 최종 체크섬.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F07-01 | 동일 스냅샷 | 기록용 가짜 정책 3개: 첫 `decide()`가 불리기 전에 그 Tick의 관측 3개가 모두 만들어져 있고, 모든 관측의 다른 Agent 위치가 Tick 시작 상태와 같음 |
| T-F07-02 | fallback | `RuntimeError`를 던지는 정책 → `WAIT` 제출, `Fallback(reason="POLICY_ERROR")`, 에피소드 계속. 문자열 `"MOVE"` 반환 → `BAD_RETURN`. 벽으로 가는 정상 `PolicyDecision` → fallback 없음, outcome `BLOCKED_WALL` |
| T-F07-03 | 기록 내용 | `AgentDecisionRecord`에 policy_id, 요청 행동(직렬화), reason_summary(200자 이하로 잘림), latency_ns ≥ 0 |
| T-F07-04 | 재현 | 시드 42, `greedy,greedy,random`을 두 번 → Tick별 체크섬 열과 점수 동일. `PYTHONHASHSEED`가 다른 하위 프로세스 2개에서도 동일 |
| T-F07-05 | 30시드 완주 | 시드 1000~1029 × lineup `RRR`, `GGG`, `RGG` → 예외 없이 종료, 마지막 Tick ≤ `max_ticks`, 모든 Agent가 비활성 |
| T-F07-06 | CLI 정상 | `run --scenario resource_race --seed 42 --policies random,greedy,greedy` → 종료 코드 0, 출력에 체크섬 64자리 hex |
| T-F07-07 | CLI 입력 오류 | 정책 2개, `--policies foo,greedy,greedy`, `--seed abc`, `--seed -1`, `--scenario nope` → 각각 종료 코드 2와 원인 메시지 |
| T-F07-08 | 성능 | `energy.initial`과 `energy.max`를 1000으로 덮어쓰고 `max_ticks=200`, `random,random,random`으로 1회 실행 → 5초 안에 끝남. 실제 진행한 Tick 수를 함께 기록. PLAN §14.3의 1초 목표 대비 실측값을 PROGRESS.md에 기록 |

T-F07-08의 5초는 느린 CI에서 불안정해지지 않게 둔 상한이다. 1초 목표 달성 여부는 기록된 측정값으로 판단한다.

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 2의 "에피소드 Runner 및 정책 실패 fallback", §14.1 "같은 Tick 동일 스냅샷 관측"(F04와 함께), "잘못된 행동과 정책 예외의 안전한 fallback"(F03과 함께), §14.2 "동일 시드·정책·설정은 동일 체크섬"을 체크한다. Phase 2 완료 기준의 "30개 시드 예외 없이 실행·재현"은 T-F07-04, T-F07-05로 확인하되 "기록이 저장된다"는 F08 후에 체크한다.

## 인터페이스 (구현됨)

F07에서 구현한 형태다. 초안과 달라진 점: `EpisodeResult`·`AgentResult`를 구체화했고(F08 `summary.json`에 필요한 `survival_ticks`, F11 T-F11-01이 비교할 `checksums` 포함), `state`·`done`·`result`는 읽기 전용 속성이다. 리스너 호출 시점과 오류 규칙은 아래 "리스너 계약"에 있다.

```python
FallbackReason = Literal["POLICY_ERROR", "BAD_RETURN"]

@dataclass(frozen=True)
class Fallback:
    reason: FallbackReason
    detail: str                    # 예외 타입과 메시지, 200자로 자름

@dataclass(frozen=True)
class AgentDecisionRecord:
    agent_id: str
    policy_id: str
    requested: dict[str, str] | None     # Action.to_dict(), 잘못된 반환이면 None
    reason_summary: str | None
    metadata: Mapping[str, str | int | bool]
    fallback: Fallback | None
    latency_ns: int

@dataclass(frozen=True)
class TickFrame:
    result: TickResult
    decisions: tuple[AgentDecisionRecord, ...]   # 이 Tick을 ACTIVE로 시작한 Agent, agent_id 순
    observations: Mapping[str, Observation]

@dataclass(frozen=True)
class AgentResult:
    agent_id: str
    policy_id: str
    status: AgentStatus
    energy: int
    inventory: int
    score: int                     # F02 score()
    survival_ticks: int            # ACTIVE로 결정한 Tick 수(DD-02)

@dataclass(frozen=True)
class EpisodeResult:
    termination_reason: TerminationReason
    ticks_run: int
    final_checksum: str
    checksums: tuple[str, ...]     # checksums[t - 1] = Tick t 뒤 상태의 체크섬
    agents: tuple[AgentResult, ...]

class TickListener(Protocol):
    def on_start(self, runner: "EpisodeRunner") -> None: ...
    def on_tick(self, frame: TickFrame) -> None: ...
    def on_end(self, result: "EpisodeResult") -> None: ...
    def on_error(self, error: BaseException, last_tick: int) -> None: ...

class EpisodeRunner:
    def __init__(self, scenario: ScenarioConfig, seed: int, lineup: Sequence[str], *,
                 policy_params: Mapping[str, Mapping[str, object]] | None = None,
                 policy_seed: int | None = None,
                 listeners: Sequence[TickListener] = ()) -> None: ...
    spec: WorldSpec
    state: WorldState
    public_rules: PublicRules
    assignments: Mapping[str, str]        # agent_id -> policy_id (DD-18)
    scenario: ScenarioConfig
    seed: int
    policy_seed: int                      # 생략 시 seed와 같음
    policies: Mapping[str, AgentPolicy]   # agent_id -> 인스턴스 (policy_id·version 기록용)
    policy_params: Mapping[str, Mapping[str, object]]  # 입력값 그대로. manifest params는 policies[id].params(기본값 포함, F06)
    done: bool                            # 읽기 전용 속성. state, result(끝나기 전 None)도 같다
    def start(self) -> None: ...          # F08에서 추가. on_start만 부른다(멱등)
    def step(self) -> TickFrame: ...
    def run(self) -> "EpisodeResult": ...
```

- `policy_params`는 정책 id별(`{"greedy": {"low_energy": 25}}`)이고 그 정책을 쓰는 모든 좌석에 같은 값이 들어간다. 등록되지 않은 정책 id는 `PolicyConfigError`, 등록됐지만 이 lineup에 없는 정책의 파라미터는 검사하지 않는다(실험의 여러 lineup이 같은 설정을 나눠 쓴다).
- 정책 수 ≠ `scenario.agents`는 `ValueError`, 알 수 없는 정책·파라미터는 `PolicyConfigError`(`ValueError` 하위), 범위 밖 시드는 `ValueError`다. CLI는 이 셋을 종료 코드 2로 바꾼다.
- 엔진은 `engine.step`처럼 모듈 속성으로 부른다. F08 T-F08-02와 F09 T-F09-06이 `mas_sandbox.core.engine.step`을 바꿔 끼워 실패를 만든다.

### 리스너 계약

- `on_start(runner)`: 첫 `step()`이 Tick을 처리하기 전에 한 번. `run()` 없이 `step()`만 부르는 Viewer(F11)에서도 같다. F08에서 더한 `start()`를 먼저 부르면 그때 부르고, 첫 `step()`은 다시 부르지 않는다. 다시 불러도, 끝난 Runner에서 불러도 아무것도 하지 않고, 실패한 Runner에서 부르면 `RuntimeError`다. `start()`로 시작해도 `on_start` 안에서 부른 `step()`은 `RuntimeError`다(F08 리뷰에서 재진입 가드가 빠진 것을 찾아 고쳤다). CLI는 이것으로 기록 디렉터리 충돌(종료 코드 2)을 Tick 진행 중 실패(1)와 가른다. 한 리스너의 `on_start`가 실패하면 앞서 시작한 리스너에만 `on_error(error, 0)`로 알리고 다시 던진다. 실패한 리스너 자신과 아직 시작하지 않은 리스너에는 알리지 않는다(시작하지 못한 기록기가 이미 있던 디렉터리에 실패 기록을 쓰지 않게, T-F08-03).
- `on_tick(frame)`: Tick마다. 상태 갱신 전이라 `runner.state`는 아직 Tick 시작 상태다.
- `on_end(result)`: 마지막 Tick의 `on_tick` 뒤에 한 번. 한 리스너가 실패해도 나머지 리스너의 `on_end`를 모두 부르고 첫 예외를 낸다(다른 실패는 note). `on_error`는 부르지 않는다(이미 `on_end`를 받은 리스너가 실패 알림을 또 받지 않게).
- `on_error(error, last_tick)`: 관측 생성·엔진·`on_tick`에서 예외(`KeyboardInterrupt` 포함)가 나면 모든 리스너에 알린 뒤 다시 던진다. `last_tick`은 마지막으로 끝난 Tick(= `runner.state.tick`)이고, 실패한 Tick의 상태는 반영하지 않는다. 리스너 B의 `on_tick`이 실패하면 앞선 리스너 A는 이미 그 Tick을 받았으므로, A가 받은 마지막 Tick은 `last_tick + 1`일 수 있다. 한 리스너의 `on_error`가 예외를 내도 나머지 리스너에 알리고, 원래 예외에 note로 남긴다.
- 실패한 Runner와 끝난 Runner의 `step()`·`run()`, 리스너 안에서 다시 부른 `step()`은 `RuntimeError`다.

## 위험·미결정

- 정책 호출 순서가 결과에 영향을 주지 않으려면 정책끼리 상태를 공유하지 않아야 한다. 이는 F06의 T-F06-06과 DD-30으로 막는다.
