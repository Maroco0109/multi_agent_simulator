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

## 인터페이스 (초안)

```python
class RunLogError(Exception):
    def __init__(self, path: Path, line: int | None, reason: str) -> None: ...

@dataclass(frozen=True)
class RecordedRun:
    manifest: Mapping[str, object]
    spec: WorldSpec
    initial_state: WorldState
    ticks: tuple[Mapping[str, object], ...]
    summary: Mapping[str, object] | None
    partial: bool

@dataclass(frozen=True)
class VerifyReport:
    ok: bool
    ticks_checked: int
    first_mismatch: int | None
    detail: str | None

@dataclass(frozen=True)
class ReplayFrame:
    tick: int
    state: WorldState
    records: tuple[Mapping[str, object], ...]   # tick 0이면 빈 tuple

def load_run(run_dir: Path, *, allow_partial: bool = False) -> RecordedRun: ...
def verify_run(run: RecordedRun) -> VerifyReport: ...
def iter_frames(run: RecordedRun) -> Iterator[ReplayFrame]: ...
```

## 위험·미결정

- 엔진 규칙을 고치면 이전 기록의 검증은 실패하는 것이 정상이다. 보기(F11)는 스냅샷을 쓰므로 계속 동작한다. 규칙 변경 PR에는 "이전 기록 검증 불가"를 적는다.
