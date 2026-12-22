# MM-04 · SQLite 회차 저장과 중단 복구

2026-12-22 · [4차 계획](../FOURTH_ADVANCED_PLAN.md) · [기록 이관](29-mm-migration.md) · [실행 코드](../../scripts/mm_session.py) · [강제 종료 시험](../../tests/unit/test_mm_crash.py) · [복구 시험](../../tests/unit/test_mm_session.py)

**B군 시드 11을 3회차에서 멈추고 새 프로세스로 10회차까지 실행했다.** 제안 10건, 경기 1,100건과 요약 CSV가 기존 SI-03 원본과 바이트 단위로 일치했다. 최종 전략은 v2, 파라미터는 `[30, 3, 30, 0, 0]`이다. 완료된 세션을 다시 열어 내보내도 요청 ID는 고유한 10개로 유지됐다.

## 저장 경계

기존 JSON 경로와 SQLite 경로는 제안 생성·옵션 검증·채택 판정 규칙을 공유한다. SQLite 실행은 DB를 기준으로 재개한다. 기존 JSON 실행 방식은 그대로 사용할 수 있다.

1. 개발 경기를 계산하고 세션·직전 상태·입력으로 만든 요청 ID와 입력을 `requests`에 저장한 뒤 커밋한다. 응답자 호출 중에는 쓰기 트랜잭션을 유지하지 않는다.
2. 응답과 사용량, 후보를 별도 커밋한다. 부모·후보 경기도 쓰기 트랜잭션 밖에서 계산한다.
3. 판정, 경기, 참조 순서, 방문 전략, 보상, 채택 버전과 다음 회차를 한 트랜잭션으로 확정한다. 요청은 `done`으로 바꾸고 중간 본문은 비운다. 완료 기록은 `step_details`와 `games` 등에 남는다. 같은 응답을 다시 확정하려 하면 거부한다.
4. 재접속 시 실행 ID와 실험군·시드, 계약 전체, 완료 이력과 대기 중인 응답의 해시, 활성 전략 파일을 검사한다. CSV와 JSONL은 요청할 때만 새 출력 디렉터리에 만든다.

스키마 v3으로 변경하기 전에 DB를 백업한다. MM-03 DB의 임시 복사본에서 새 실행을 추가한 뒤 기존 완료 세션 18개와 경기 19,800건의 개수, 외래 키와 DB 무결성을 확인했다. 실측 실행은 원본과 분리한 `runs/mm/mm-04`에 있다.

## 강제 종료 시험

테스트용 F군은 첫 회차에 한 번 채택하고 두 번째 회차에 5점 개선이 가능한 소형 평가자를 썼다. 각 지점에서 자식 프로세스를 `os._exit(77)`로 종료하고 두 번 재접속했다. 아래 호출 수는 두 번째 회차에 한정한다.

| 종료 지점 | 종료 전 호출 | 복구 시 추가 호출 | 두 번째 판정 | 최종 버전 | 누적 보상 |
|---|---:|---:|---|---|---:|
| 요청 커밋 직후 | 0 | 0 | 오류 | v1 | 0 |
| 응답 커밋 직후 | 1 | 0 | 채택 | v2 | 5 |
| 판정 쓰기 후 커밋 직전 | 1 | 0 | 채택 | v2 | 5 |
| 판정 커밋 직후 | 1 | 0 | 채택 유지 | v2 | 5 |

요청만 남으면 외부 호출의 성공 여부를 알 수 없다. 해당 요청에 대해 따로 기록한 응답이 있으면 복구 시 `prepare(respond, recorded=...)`로 전달할 수 있다. 없으면 자동 재호출 없이 `response_unknown` 오류로 한 기회를 소진한다. 연속 오류 3회에서 종료한다. 외부 모델이 정확히 한 번 실행된다는 보장은 없다.

## 로컬 재현

저장소 루트에서 새 실험 경로를 사용한다. CLI는 규칙 기반 B군을 사용해 외부 모델 호출 없이 실행한다. 다른 응답자는 `SQLiteSession.prepare`에 함수로 전달한다.

```sh
export PYTHONPATH=src:scripts OMP_NUM_THREADS=1
root=runs/mm/mm-04-demo
.venv/bin/python scripts/mm_session.py "$root" replay --until 3
.venv/bin/python scripts/mm_session.py "$root" replay --resume --export "$root/exports/B-11"
for file in history.jsonl games.jsonl summary.csv; do
    cmp "$root/exports/B-11/$file" "runs/si-03/B-11/$file" || break
done
.venv/bin/python -m pytest -q tests/unit/test_mm_crash.py tests/unit/test_mm_session.py
```

이번 검증은 단일 쓰기 프로세스와 기존 10회 제한을 전제로 한다. 재개 시 완료된 제안 상세를 읽고 과거 경기 본문은 내보낼 때 읽는다. 검색을 위한 SQL 조회와 180개 제안 전체의 선택 순서 재현은 MM-05에서 검증한다.
