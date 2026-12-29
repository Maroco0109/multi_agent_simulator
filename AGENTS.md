# Multi-agent simulator 연구 지침

현재 요청과 작업 트리를 확인한 뒤 필요한 문서만 읽는다. 이 파일은 Codex와 Claude가 공유한다.

- 먼저 `git status -sb`, 최근 커밋과 `docs/PROGRESS.md` 마지막 항목을 대조한다. 이전 대화나 업무 일지와 다르면 차이를 밝힌다.
- 모델·정책 실험 전 [연구 절차](docs/agent/research.md)와 [자원 예산](docs/RESOURCE_BUDGET.md)을 읽는다. 결함 수정은 해당 회귀 검사를 먼저 재현한다.
- 구현과 평가를 분리한다. 최종 평가 자료, 동결한 코드·설정, 기존 체크포인트를 성능 개선 목적으로 덮어쓰지 않는다.
- 공개 평가 데이터는 재현에만 쓴다. 학습·튜닝 입력은 생성 전에 제외 여부를 검사한다. 실험은 개발용 새 경로에 쓰고 동시 실행 간 DB와 출력 경로를 분리한다.
- 상태 확인은 [5차 결과](docs/ADVANCED_05.md), [리뷰](docs/REVIEW_CO08.md), [실험 목록](docs/EXPERIMENTS.md), 명령은 [사용법](docs/USAGE.md)을 참조한다.
- 검증은 관련 테스트 → 결과 재현 → 통합 전 `sh scripts/ci.sh` 순서로 넓힌다. 전체 CI는 가상환경을 동기화한다. 진행 중인 학습 환경과 겹치지 않게 한다.
- Hermes Bridge에서는 프로젝트 MCP와 run_tests, 전용 게시 도구의 경계를 지킨다. 승인과 머지는 Mac에서 PR별로 분리한다. 로컬 작업의 외부 게시 권한은 현재 요청에서 확인한다.
- 결과에는 커밋과 작업 트리 상태, 실행 명령, 근거 경로, 실패·미검증 항목을 남긴다. 팀 병렬 작업은 모듈별 소유권을 나누고 리더가 통합 검증한다.

## 연구 스킬
공통 원본은 `.agents/skills/`이고 Claude는 `.claude/skills/`의 상대 링크를 사용한다. 자동 탐색이 없는 실행기에서는 대응하는 SKILL.md를 읽는다.
- 설계 → mas-experiment-design, 파일럿·재개 → mas-run-experiment
- 정책 비교 → mas-evaluate-policy, 원인 분석 → mas-failure-analysis
- 5차 공개 기록 검증 → mas-reproduce-result
