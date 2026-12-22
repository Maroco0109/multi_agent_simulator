# CI-02 · GitHub Actions에서 PR 검사

2026-12-22 · [계획](../FOURTH_HALF_ADVANCED_PLAN.md) · [워크플로](../../.github/workflows/ci.yml) · [공통 검사 환경](35-ci-environment.md)

## 실행 범위

[CI-01 스크립트](../../scripts/ci.sh)를 표준 Ubuntu 실행기 한 대에서 실행한다. GitHub에서 표시되는 검사 이름은 **Python 3.12 checks**다. 아래 이벤트는 해당 워크플로 파일이 반영된 뒤에 적용된다.

| 이벤트 | 대상 | 처리 |
|---|---|---|
| pull_request | 목적지가 develop 또는 main인 PR | PR별로 최신 수정본을 검사하고 이전 실행을 취소한다. |
| push | develop 또는 main | 반영된 브랜치의 커밋을 검사한다. PR 검사와 실행 그룹을 분리한다. |
| workflow_dispatch | 기본 브랜치에 워크플로가 등록된 뒤 선택한 참조 | Actions에서 수동 재실행할 수 있다. |

checkout과 setup-uv는 전체 커밋 SHA로 고정했다. 저장소 읽기 권한만 부여하며 checkout 이후 Git 인증 정보를 남기지 않는다. 외부 API 키나 모델 없이 실행하고 JUnit 원본은 업로드하지 않는다. 작업 제한은 20분이다. 대기 시간과 설치 시간을 포함한 비용 평가는 CI-06에서 진행한다.

## 실패했을 때

1. PR의 검사 상세에서 실패한 단계와 최초 오류를 확인한다. 환경 준비 실패와 테스트 실패를 구분한다.
2. 같은 커밋에서 uv 0.13.15로 `sh scripts/ci.sh`를 실행한다. 원본 없는 공개 환경과 비교할 때는 기존 runs를 지우지 말고 별도의 새 클론을 사용한다.
3. 수정 커밋을 같은 PR에 올려 최신 SHA의 결과를 확인한다. 취소된 실행은 통과로 집계하지 않는다. 필수 검사 지정과 브랜치 보호는 별도 저장소 설정이다.

## 진단용 PR 실행 기록

[초안 PR #67](https://github.com/Maroco0109/multi_agent_simulator/pull/67)은 develop을 대상으로 한 검증 전용 PR이다. 진단 테스트가 포함된 커밋은 병합하지 않는다.

| 진단 커밋 | 확인 항목 | 실행 증거 |
|---|---|---|
| 180492d | 실패 감지 | [첫 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50998895596)에서 test_ci_failure_probe만 실패했다. 나머지는 1,217개 통과, ADV-07 감사 1개 제외였다. |
| c2156ba | 최신 커밋 우선 | 의도적 실패를 제거한 다음 [두 번째 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50999559541)이 진행 중일 때 문서를 추가로 푸시했다. 이전 실행은 자동 취소됐다. |
| 6cf36ed | 복구 확인 | [최종 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50999636155)에서 Python 3.12.16, pytest 1,217개 통과·1개 제외(155.16초), Ruff·mypy·SI·MM 공개 데모 검증까지 성공했다. |

최종 작업은 2분 48초 걸렸다. 단일 작업의 시작부터 종료까지이며 대기 시간은 제외했다. PR을 병합 없이 닫고 진단용 원격 브랜치를 정리했다. 이후 [develop 첫 push 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51001169478)도 3분 12초 만에 성공했다. f9242ea 기준 1,217개 통과, ADV-07 감사 1개 제외이며 CI-03 변경은 포함하지 않는다. main push와 수동 실행은 기본 브랜치에 설정을 반영한 후 확인한다.
