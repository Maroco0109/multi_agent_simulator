# F11 — 관찰 Viewer

Phase 3 · 의존: F07, F10 · PLAN §12.1, D05

## 목적

실행 중인 에피소드나 저장된 기록을 2D 격자로 보여 주고 Play/Pause/Step/Speed/Reset과 Agent 선택을 제공한다. Viewer는 상태를 보여 주기만 하고 규칙을 구현하지 않는다.

## 범위

포함
- `viewer/controller.py`: Pygame을 import하지 않는 `ViewerController`와 `LiveSource`·`ReplaySource`(DD-28)
- `viewer/pygame_viewer.py`: 렌더링과 키 입력
- `run --view`, `replay <dir> --view`
- Pygame 계열 의존성: `viewer` optional 그룹 + 개발 그룹

범위 밖
- 웹 대시보드, 원격 관찰 → PLAN D05 재검토 시
- 마우스 기반 편집, 실행 중 규칙 변경 → 계획 없음

## 구현 단계

1. 라이브러리 확인: 개발 Python(3.12)에 `pygame`과 `pygame-ce`를 각각 설치해 창 열기·그리기 예제가 도는지 확인하고, 고른 쪽과 버전을 DD-28에 적는다. 라이브러리 API는 그 시점 공식 문서로 확인한다. → 완료: DD-28에 결과가 적혀 있고 `uv.lock`에 고정됐다.
2. 의존성: `[project.optional-dependencies] viewer`와 개발 그룹에 같은 패키지를 넣는다. 미설치 상태에서 `--view`를 쓰면 "`viewer` 의존성 필요" 안내와 종료 코드 2. → 완료: T-F11-06 통과.
3. 컨트롤러: 명령 `play`, `pause`, `step`, `set_speed(ticks_per_sec)`(1, 2, 5, 10, 30), `reset`, `select_agent(id)`, `toggle_view`(전체/선택 Agent 관측). `update()`는 생성자에서 받은 `clock`으로 경과 시간을 재고, 누적 시간이 `1/speed`를 넘을 때마다 Source의 다음 Tick을 가져온다. Live reset은 같은 설정·시드로 Runner를 새로 만들고, Replay reset은 Tick 0으로 돌아간다. → 완료: T-F11-01~T-F11-04 통과.
4. 렌더러: PLAN §12.1 배치(왼쪽 격자, 오른쪽 Tick/Seed/Status·선택 Agent 정보·최근 이벤트 10줄, 아래 조작 안내). 선택 Agent의 시야 마름모 표시. 관측 모드는 F04 관측에 없는 칸을 어둡게, 보이지 않는 자원·Agent를 숨긴다(기록에 관측이 없으면 F10 `iter_frames` 3단계 규칙대로 직전 프레임 상태와 `initial_state.json`의 `public_rules`로 다시 계산. F10의 `observation_at(run, tick, agent_id)`가 이 계산이다. 기록된 관측은 `ReplayFrame.observations`에 있다. `build_observation()`은 ACTIVE가 아닌 Agent에 `ValueError`이므로, 직전 프레임에서 이미 비활성인 Agent는 관측 모드를 끄거나 마지막 관측을 보여 준다). → 완료: T-F11-05 통과.
5. 키: `Space` 재생/정지, `→` 한 Tick, `+`/`-` 속도, `R` 리셋, `1`~`9`·`Tab` Agent 선택, `V` 관측 모드, `Esc` 종료. → 완료: README에 키 표가 있고 직접 실행해 확인했다.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F11-01 | Headless 일치 | 시드 42, `random,greedy,greedy`를 `LiveSource` 컨트롤러로 끝까지 step → Tick별 체크섬 열이 `EpisodeRunner.run()`과 같음 |
| T-F11-02 | 속도 무관 | 가짜 시계로 속도를 1 → 30 → 5로 바꾸며 진행 → 체크섬 열이 T-F11-01과 같음 |
| T-F11-03 | Reset | 20 Tick 진행 후 reset → tick 0. 다시 진행한 1~20 Tick 체크섬이 처음과 같음 |
| T-F11-04 | Replay 무변경 | `ReplaySource`로 재생·정지·리셋을 해도 기록 파일 바이트가 그대로이고 상태 열이 events의 `state` 열과 같음 |
| T-F11-05 | 렌더 smoke | `SDL_VIDEODRIVER=dummy`에서 Live·Replay 각각 30프레임 렌더링, 예외 없음 |
| T-F11-06 | 의존성 없음 | Pygame import가 실패하도록 만든 환경에서 `run --view` → 종료 코드 2와 안내 문구. `controller.py`는 Pygame 없이 import됨 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. 직접 창을 띄워 Play/Pause/Step/Speed/Reset/Agent 선택/관측 모드를 확인하고 PROGRESS.md에 적는다(무인 작업에서 창 확인을 못 했으면 그렇게 적는다). PLAN §13 Phase 3의 "Pygame 격자 렌더링…", "선택 Agent 정보, 이벤트 로그, 관측 범위 표시", "Play/Pause/Step/Speed/Reset 제어", §14.2 "Viewer와 Headless의 상태 전이 일치"를 체크한다. F12가 이미 머지돼 있으면 PLAN §17 MVP 완료 정의를 하나씩 점검해 PROGRESS.md에 적는다.

## 인터페이스 (구현)

`src/mas_sandbox/viewer/controller.py`(Pygame 없음)와 `pygame_viewer.py`. 초안에 `ViewFrame.termination_reason`·`visions`·`next_visions`, `FrameSource.info`(`SourceInfo`), 렌더링용 관측 요약 `Vision`을 더했다. 세부 규칙(기록하지 않는 `run --view`, 관측 프레임 대응, 속도·따라잡기)은 DD-28.

```python
SPEEDS = (1, 2, 5, 10, 30)          # Tick/초, 기본 5

@dataclass(frozen=True)
class Vision:                        # Tick `tick`에 결정하며 받은 관측의 요약
    agent_id: str; tick: int; position: Position; energy: int; inventory: int
    cells: frozenset[Position]; resources: Mapping[Position, Resource]
    agents: Mapping[str, Position]; recorded: bool

@dataclass(frozen=True)
class ViewFrame:
    tick: int
    spec: WorldSpec
    state: WorldState                # Tick `tick` 뒤 상태(0이면 초기 상태)
    records: tuple[Mapping[str, object], ...]   # events 줄 `agents`와 같은 형식
    checksum: str
    done: bool
    termination_reason: str | None
    visions: Mapping[str, Vision]    # 프레임 k = Tick k 관측, 비활성 Agent는 마지막 관측(관측 모드)
    next_visions: Mapping[str, Vision]  # 프레임 k 상태로 만든 Tick k+1 관측, ACTIVE만(전체 보기 시야)

class FrameSource(Protocol):
    info: SourceInfo                 # mode live/replay, name, seed, agent_id → policy_id
    def current(self) -> ViewFrame: ...
    def advance(self) -> ViewFrame | None: ...     # 끝이면 None
    def reset(self) -> ViewFrame: ...

class LiveSource:                    # EpisodeRunner.step(), reset은 같은 인자로 새 Runner
    def __init__(self, scenario, seed, lineup, *, policy_params=None, policy_seed=None): ...
class ReplaySource:                  # load_run()의 RecordedRun을 iter_frames() 스냅샷 그대로
    def __init__(self, run: RecordedRun): ...

class ViewerController:
    def __init__(self, source: FrameSource, clock=time.monotonic, *, speed=5): ...
    def play(self) / pause(self) / toggle_play(self) / step(self) -> None: ...
    def set_speed(self, ticks_per_sec: int) / faster(self) / slower(self) -> None: ...
    def reset(self) -> None: ...
    def select_agent(self, agent_id) / select_index(self, i) -> bool / select_next(self): ...
    def toggle_view(self) -> None: ...
    def update(self) -> int: ...     # 이번에 나아간 Tick 수
    def vision(self) -> Vision | None: ...       # 선택 Agent의 visions
    def next_vision(self) -> Vision | None: ...  # 선택 Agent의 next_visions
    frame: ViewFrame; playing: bool; ended: bool; log: deque[str]

def describe_events(frame: ViewFrame) -> list[str]: ...   # fallback·실패·수집·상태 변화·종료

class PygameViewer:                  # pygame_viewer.py
    def handle_key(self, key: int, unicode: str = "") -> bool: ...   # Esc면 False
    def frame_once(self) -> bool: ...                                 # 이벤트→update→그리기
    def run(self, fps: int = 60) -> None: ...
def run_viewer(controller: ViewerController) -> None: ...
```

CLI: `run ... --view`(`--headless`·`--out`·`--record-observations`와 함께 쓸 수 없음), `replay RUN_DIR --view [--allow-partial]`. `viewer` 의존성이 없으면 안내 문구와 종료 코드 2, 창을 정상으로 닫으면 0, Viewer 실행 중 오류(디스플레이 없음, Runner 실패)는 1.

## 위험·미결정

- 무인 환경에서는 실제 창을 볼 수 없다. 자동 테스트는 컨트롤러와 dummy 드라이버 렌더링까지만 보장하고, 화면 품질은 사용자가 직접 확인한다.
