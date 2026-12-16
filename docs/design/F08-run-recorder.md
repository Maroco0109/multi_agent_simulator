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
2. 시작(`on_start`): run 디렉터리를 `exist_ok=False`로 만들고(DD-22, 충돌 시 종료 코드 2), `manifest.json`(status `running`)과 `initial_state.json`을 쓴다. → 완료: T-F08-03 통과.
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

## 인터페이스 (초안)

```python
SCHEMA_VERSION = 1

class RunRecorder:   # TickListener. manifest 값은 on_start(runner)에서 runner 속성(F07)으로 얻는다
    def __init__(self, run_dir: Path, *, record_observations: bool) -> None: ...

def make_run_id(scenario: str, seed: int, now: datetime) -> str: ...
```

## 위험·미결정

- flush만 하고 fsync는 하지 않는다. 프로세스가 죽는 경우는 막지만 전원 차단은 막지 못한다. 실험 규모에서 문제가 되면 그때 fsync를 넣는다.
- `git_commit`은 `git rev-parse HEAD`를 하위 프로세스로 얻는다. telemetry 모듈의 일이고 코어는 git을 모른다.
