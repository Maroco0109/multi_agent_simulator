# F08 — 실행 기록

Phase 2 · 의존: F07 · PLAN §8.1, §8.2, §15

## 목적

Runner 리스너로 동작해 `runs/<run_id>/`에 manifest·초기 상태·Tick 이벤트·요약을 남긴다. 실행이 중간에 죽어도 마지막으로 끝난 Tick까지는 읽을 수 있게 한다.

## 범위

포함
- `telemetry/schema.py`: `SCHEMA_VERSION = 1`, 직렬화 함수
- `telemetry/recorder.py`: `RunRecorder`(TickListener 구현)
- `run` 명령에 기록 연결: `--out DIR`(기본 `runs`), `--no-record`, `--record-observations/--no-record-observations`

범위 밖
- 지표 계산과 요약의 `metrics` 블록 → F09
- 리플레이 읽기·검증 → F10
- 컬럼형 파일, DB → PLAN D04 재검토 시

## 구현 단계

1. 직렬화: Action, Observation(`to_dict()`), `AgentTickRecord`, `AgentDecisionRecord`, 상태(DD-13의 정규화 dict 재사용). → 완료: T-F08-05 통과.
2. 시작(`on_start`): run 디렉터리를 `exist_ok=False`로 만들고(DD-22, 충돌 시 종료 코드 2), `manifest.json`(status `running`)과 `initial_state.json`을 쓴다. CLI는 Tick을 진행하기 전에 `EpisodeRunner.start()`를 따로 불러 이 단계의 `FileExistsError`를 종료 코드 2로, 그 밖의 시작 실패를 1로 가른다. → 완료: T-F08-03 통과.
3. Tick(`on_tick`): `events.jsonl`에 DD-20 형식 한 줄을 append하고 flush한다. → 완료: T-F08-01 통과.
4. 종료(`on_end`): `summary.json`을 쓰고 manifest status를 `completed`로 바꾼다. manifest 갱신은 임시 파일에 쓴 뒤 `os.replace`로 교체한다. → 완료: T-F08-01 통과.
5. 실패(`on_error`): `summary.json`에 `status: failed`, 오류 타입·메시지, `last_tick`을 쓰고 manifest를 `failed`로 바꾼다. CLI는 종료 코드 1. → 완료: T-F08-02 통과.

## 파일 내용

`manifest.json`: `schema_version`, `run_id`, `created_at`(UTC ISO 8601), `engine_version`(`mas_sandbox.__version__`), `git_commit`, `git_dirty`(git을 못 쓰면 둘 다 `null`), `python_version`, `platform`, `scenario`(`ScenarioConfig.to_dict()` 최종값), `map_sha256`(`ScenarioConfig.map_sha256`, 설정 로드 때 읽은 맵 바이트의 해시), `seed`, `policy_seed`, `lineup`(`[{agent_id, policy_id, policy_version, params}]`, 값은 인스턴스의 `policy_id`·`version`·`params`(F06, 기본값까지 채운 값)), `record_observations`, `status`, `error`. 인증정보나 환경 변수는 넣지 않는다.

`initial_state.json`: `schema_version`, `spec`(격자를 행 문자열 목록으로 — `#` 벽, `.` 빈 칸, `E` 이번 에피소드에 선택된 탈출구만, 시작점 숫자와 선택되지 않은 후보는 쓰지 않음 — 그리고 `rules`, `agent_ids`, `collision_seed`), `public_rules`(F04 `PublicRules`), `static_hash`, `state`(tick 0 정규화 dict), `checksum`.

`events.jsonl` 한 줄(DD-20):

```json
{"schema_version": 1, "tick": 12, "priority": ["agent_02", "agent_01", "agent_03"],
 "agents": [{"agent_id": "agent_01", "policy_id": "greedy",
             "requested_action": {"type": "MOVE", "direction": "E"},
             "submitted_action": {"type": "MOVE", "direction": "E"},
             "fallback": null, "applied_action": {"type": "WAIT"},
             "outcome": "COLLISION_LOST",
             "position_before": [5, 8], "position_after": [5, 8],
             "energy_before": 74, "energy_after": 73,
             "inventory_before": 1, "inventory_after": 1,
             "status_after": "ACTIVE", "collected": null,
             "reason_summary": "rule3 LOOT (6,8) d=1", "metadata": {}, "latency_ns": 41250}],
 "resource_changes": [],
 "state": {"static": "…", "tick": 12, "agents": [["agent_01", 5, 8, 73, 1, "ACTIVE"]], "resources": []},
 "checksum": "…", "terminated": false, "termination_reason": null,
 "observations": {"agent_01": {}}}
```

`observations`는 `record_observations`가 참일 때만 있다. `requested_action`은 정책이 낸 행동, `submitted_action`은 엔진에 넣은 행동(fallback이면 WAIT)이다. F10 검증은 `submitted_action`으로 엔진을 다시 돌린다(`applied_action`이 아니다. 그래야 충돌 해소도 함께 검증된다). `reason_summary`, `metadata`, `latency_ns`, `observations`는 체크섬 대상(`state`)에 들어가지 않는다.

`summary.json`: `schema_version`, `status`(`completed`/`failed`), `termination_reason`, `ticks_run`, `final_checksum`, `agents`(`[{agent_id, policy_id, status, inventory, score, survival_ticks}]`, 값은 `on_end`가 받는 F07 `EpisodeResult`의 `agents`), 실패 시 `error`, `last_tick`(`on_error`의 인자).
F08 구현: 실패한 실행의 요약은 `{schema_version, status: "failed", error, last_tick}` 네 키만 갖는다(끝나지 않은 에피소드에는 종료 이유·최종 체크섬·점수가 없다). `error`는 `{type, message}`이고 manifest의 `error`에도 같은 값이 들어간다(정상 종료면 `null`).

형식 세부(F08 구현):
- 모든 파일은 `ensure_ascii=True`, `allow_nan=False`인 JSON이고 ASCII로 쓴다. 정책이 낸 문자열에 짝 없는 서로게이트가 있어도 `\ud800`으로 이스케이프되어 쓰기에서 깨지지 않는다.
- `events.jsonl`은 공백 없는 한 줄(`separators=(",", ":")`), 나머지 셋은 들여쓰기 2칸이다. 키 순서는 위 목록 순서이고 `metadata`만 키 순으로 정렬한다(정책이 dict를 만든 순서가 기록 바이트에 닿지 않게).
- `observations`의 값은 F04 `Observation.to_dict()`이고 그 Tick을 ACTIVE로 시작한 Agent만 agent_id 순으로 담는다.
- `manifest.json`과 `summary.json`은 임시 파일(`<이름>.tmp`)에 쓴 뒤 `os.replace`로 바꿔 끼운다. 종료할 때 events를 닫고 summary를 쓴 다음 manifest를 마지막에 바꾸므로, manifest status가 `completed`·`failed`면 나머지 파일도 끝난 상태다.
- `created_at`은 `2026-12-16T03:04:05+00:00` 형식(초 단위)이고 CLI가 run_id를 만든 시각과 같다.
- `git_commit`·`git_dirty`는 엔진 코드(`mas_sandbox` 패키지 위치)의 저장소에서 `git --no-optional-locks rev-parse HEAD`, `status --porcelain`으로 얻는다. dirty는 추적 중인 파일의 변경과 추적하지 않는 새 파일을 모두 센다(무시된 `runs/`·`.venv/`는 git이 보이지 않는다). 커밋하지 않은 새 모듈로 실행한 기록이 깨끗하다고 남지 않게 하려는 것이다. 프로세스에서 한 번만 묻는다(실험의 에피소드마다 하위 프로세스를 띄우지 않으려고).

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F08-01 | 정상 기록 | 파일 4개 존재. manifest status `completed`. events 줄 수 = `ticks_run`, Tick 번호 1..N 연속. 각 줄 `checksum` = 그 줄 `state`의 `canonical_json` SHA-256 |
| T-F08-02 | 실패 기록 | 엔진 `step`을 Tick 5에서 예외가 나게 바꿈 → manifest `failed`, summary `last_tick: 4`, events 4줄, CLI 종료 코드 1 |
| T-F08-03 | 디렉터리 충돌 | 같은 run_id 디렉터리가 있으면 종료 코드 2, 기존 파일 내용 그대로 |
| T-F08-04 | 관측 기록 옵션 | `--no-record-observations` → 어떤 줄에도 `observations` 키 없음 |
| T-F08-05 | 결정론 | 같은 시드 두 실행(서로 다른 `--out`, DD-22)의 events에서 `latency_ns`만 빼면 바이트 단위로 같음. manifest는 `run_id`·`created_at`만 다름 |
| T-F08-06 | 민감 정보 없음 | manifest 최상위 키 집합이 위 목록과 정확히 같음 |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 2의 "JSONL 이벤트 및 JSON 요약 저장"과, F07이 머지되어 있으면 Phase 2 완료 기준의 "기록이 저장된다"를 체크한다.

## 인터페이스 (구현됨)

초안과 달라진 점: `RunRecorder`에 `created_at`(시각 주입)과 `close()`를 더했고, 직렬화 함수를 `telemetry/schema.py`에 두었다. Runner에는 `start()`를 더했다(F07 문서).

```python
# telemetry/schema.py
SCHEMA_VERSION = 1
def spec_to_dict(spec: WorldSpec) -> dict[str, JsonValue]: ...          # initial_state.json의 spec
def initial_state_to_dict(spec, spec_hash, state, public_rules) -> dict[str, JsonValue]: ...
def agent_to_dict(record: AgentTickRecord, decision: AgentDecisionRecord) -> dict[str, JsonValue]: ...
def event_to_dict(frame: TickFrame, spec_hash: str, *, record_observations: bool) -> dict[str, JsonValue]: ...
def completed_summary(result: EpisodeResult) -> dict[str, JsonValue]: ...
def failed_summary(error: BaseException, last_tick: int) -> dict[str, JsonValue]: ...
def dumps_line(obj) -> str: ...        # events.jsonl 한 줄
def dumps_document(obj) -> str: ...    # manifest·initial_state·summary

# telemetry/recorder.py
class RunRecorder:   # TickListener. manifest 값은 on_start(runner)에서 runner 속성(F07)으로 얻는다
    def __init__(self, run_dir: Path, *, record_observations: bool,
                 created_at: datetime | None = None) -> None: ...   # None이면 on_start 시각(UTC)
    run_dir: Path
    run_id: str                       # run_dir.name
    def close(self) -> None: ...      # 끝나기 전에 Runner를 버릴 때 events 파일을 닫는다(여러 번 불러도 됨)

def make_run_id(scenario: str, seed: int, now: datetime) -> str: ...  # now는 시간대 필수, UTC로 바꿔 씀
def git_revision() -> tuple[str | None, bool | None]: ...           # (commit, dirty), 프로세스당 한 번
```

- `on_start`는 쓸 내용을 모두 계산한 뒤에 디렉터리를 만든다. 준비 중 예외로 빈 디렉터리가 남지 않는다. 디렉터리가 이미 있으면 `FileExistsError`이고, Runner 계약상 시작하지 못한 리스너는 `on_error`를 받지 않으므로 기존 내용은 그대로다.
- `on_error`는 events를 `last_tick`까지로 잘라 낸 뒤 실패 기록을 쓴다. 그래서 실패 기록의 events 줄 수는 항상 `summary.last_tick`이다. 잘라야 하는 경우: 뒤 리스너가 같은 Tick의 `on_tick`에서 실패했을 때(기록기는 이미 그 줄을 썼고 Runner의 `last_tick`은 하나 작다), 쓰기와 flush 사이에 Ctrl-C가 왔을 때(버퍼의 줄이 닫을 때 디스크에 닿는다), 디스크가 차서 반쯤 쓴 줄이 남았을 때. 이를 위해 events는 바이너리로 열고 Tick마다 flush를 마친 바이트 수를 기억한다. 닫다가 난 예외는 삼키고 실패 기록을 먼저 남긴다. 정상 종료(`on_end`)에서는 반대로 닫기가 실패하면 `completed`로 표시하지 않고 예외를 낸다.
- `on_start`가 디렉터리를 만든 뒤 파일 쓰기에서 실패하면 그 디렉터리를 지운다. `exist_ok=False`로 방금 만든 디렉터리라 다른 내용이 없고, 시작하지 못한 리스너는 `on_error`를 받지 않으므로 지우지 않으면 표시 없는 반쪽 기록이 남는다.
- `on_error`는 시작하지 않았거나 이미 끝난 기록이면 아무것도 쓰지 않는다. `on_tick`·`on_end`를 시작 전이나 끝난 뒤에 부르면 `RuntimeError`다.
- 기록기 하나는 실행 하나에만 쓴다(`on_start`를 두 번 부르면 `RuntimeError`).
- CLI(`run`): `--out DIR`(기본 `runs`, 현재 디렉터리 기준), `--no-record`, `--record-observations/--no-record-observations`(기본 켜짐). 기록 위치는 정상 종료면 stdout 마지막 줄 `기록 <경로>`, 실행 실패면 stderr `기록 <경로>`로 알린다(기록기 자신이 끝맺지 못했을 수도 있어 성공·실패는 manifest의 status로 본다). 입력 오류(정책 수 등)는 디렉터리를 만들기 전에 끝난다.

## 위험·미결정

- flush만 하고 fsync는 하지 않는다. 프로세스가 죽는 경우는 막지만 전원 차단은 막지 못한다. 실험 규모에서 문제가 되면 그때 fsync를 넣는다.
- `git_commit`은 `git rev-parse HEAD`를 하위 프로세스로 얻는다. telemetry 모듈의 일이고 코어는 git을 모른다.
- 관측을 기록하면 파일이 커진다. 시드 42 RGG(140 Tick)에서 관측 포함 약 690KiB, 관측 없이 약 260KiB다. `experiment`(F09)는 기본으로 관측을 끈다(DD-20).
- 시각이 초 단위라 같은 명령을 1초 안에 두 번 실행하면 두 번째는 디렉터리 충돌로 종료 코드 2다(DD-22의 의도된 동작). 연달아 돌릴 때는 `--out`을 다르게 준다.
- `policy.params`의 값 타입은 지금 `str | int | bool`이라 manifest에 그대로 쓴다. float 파라미터를 들일지는 F13에서 정한다(F06 알려진 문제). 그때 `allow_nan=False`가 NaN·inf를 막는다.
