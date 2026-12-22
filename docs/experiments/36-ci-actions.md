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
