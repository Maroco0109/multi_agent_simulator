# CO-01 · 협력 실험 기준선과 기록 규격

기준 커밋은 `462d8b5`다. [5차 계획](../FIFTH_ADVANCED_PLAN.md)의 CO-01은 협력 실행 전의 호환성 검사와 자료 구조까지 다룬다. CLI의 실행 가능 시나리오는 여전히 `resource_race` 하나다.

## 기존 결과를 보호하는 경계

- [EpisodeRunner](../../src/mas_sandbox/runner/episode.py)는 현재 resource_race의 생성기와 점수 함수를 직접 호출한다. 기존 관측을 한꺼번에 만들고 정책을 호출한 뒤 엔진 결과를 리스너에 전달한다.
- [engine.step](../../src/mas_sandbox/core/engine.py)은 기존 상태와 제출 행동으로 자원 수집·탈출·에너지·종료를 계산한다. 기존 상태 직렬화와 행동 열거형, 체크섬, 기록 버전은 유지한다.
- CO-02의 결합·운반·배송 판정은 별도 전이 함수에 둔다. 이후 협력 실행기는 예정 이탈 처리 → 수신함 확정 → 동시 관측 → 제안 수집 → 통신 검사 → 운송 전이 → 기록 순으로 호출한다. 한 정책의 제안을 같은 틱의 다른 정책에 전달하지 않는다.

[회귀 테스트](../../tests/integration/test_cooperation_baseline.py)는 시드 42, greedy·frontier_memory_greedy·planner 순서의 160틱 전체 체크섬과 최종 점수 0·70·0을 고정한다. E01 설정, SI-07 공개 데이터, MM 공개 보고서는 공백과 키 순서를 무시하고 비교한다. E01 결과와 재생 검증은 기존 [E01 통합 테스트](../../tests/integration/test_e01_baseline.py)가 담당한다. 결과가 달라지면 먼저 달라진 틱이나 공개 필드를 추적한다.

## 설정과 기록

[cooperation.toml](../../configs/cooperation.toml)은 [전용 로더](../../src/mas_sandbox/scenarios/cooperation.py)로만 읽는다. 생략한 값은 공통 기본값을 사용한다. 3인·화물 1개·출구 1개이며 실제 배치 가능성과 두 칸 대형의 도달성은 CO-02에서 검사한다. 군별 통신 허용 여부와 이탈 일정은 실험 실행 조건으로 분리한다.

| 단위 | 필드와 연결 규칙 |
|---|---|
| 판 메타데이터 | 실행 ID와 판 ID로 설정·시드·초기 상태 해시·정책 버전·이탈 일정을 찾는다. 정책에는 전달하지 않는다. |
| [PolicyInput](../../src/mas_sandbox/core/cooperation.py) | 본인 상태, 보이는 지형·동료·보급·화물, 연결 상대, 개인 기억, 유효 수신함, 역할 규칙·배정·통신 잔량·허용 선택지만 전달한다. 송신 다음 틱부터 만료 틱 직전까지 유효하다. |
| [DecisionRecord](../../src/mas_sandbox/telemetry/cooperation.py) | `cooperation.decision.v1` 정규화 JSON. 실행 ID·판 ID·틱·에이전트 ID·순번으로 판단을 식별하고 입력·사유·목표·대상을 보관한다. 좌표는 [x, y] 순이다. |
| 틱별 실행 | CO-03~05에서 판단 키를 참조해 송신 제안과 거부 사유, 제출·실행 행동, 대체 사유, 전이 체크섬을 남긴다. 송신자와 메시지 순번으로 수신 기록을 연결한다. 판단 시간은 체크섬에서 제외한다. |
| DecisionOutcome | 다음 판단·이탈·종료 시 구간을 닫고 판단 키에 경과 틱, 에너지 변화, 충돌 수와 운반 틱을 연결한다. |
| TeamResult | 판당 종료 사유 한 건만 보관한다. 배송 완료만 성공으로 판정한다. |

CO-01은 입력 형태와 수신 시간 검증을 제공한다. 관측의 실제 출처와 송신자 검증, 무통신 차단, 숨은 상태 변경에 대한 입력 불변성, 기록 유무에 따른 전이 일치는 각 생성기·통신·정책·기록기를 연결할 때 검증한다.

## 재현

저장소 루트에서 다음 명령을 실행한다.

```sh
uv run pytest -q tests/unit/test_cooperation_contract.py tests/integration/test_cooperation_baseline.py
uv run pytest -q tests/integration/test_e01_baseline.py
uv run python scripts/si_demo.py --check
uv run python scripts/mm_demo.py --check
```
