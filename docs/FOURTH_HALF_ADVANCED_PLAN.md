# 4.5차 고도화 계획 · CI 자동화와 공개 데모

2026-12-22 · [CI-01 완료](experiments/35-ci-environment.md) · [CI-02 완료](experiments/36-ci-actions.md) · [CI-03 완료](experiments/37-ci-reproduction.md) · [CI-04 완료](experiments/38-ci-demo.md) · [CI-04.1 완료](experiments/40-playground.md) · [CI-05 배포 완료](experiments/39-ci-pages.md) · [CI-06 인수 완료](ADVANCED_04_5.md) · [4차 결과](ADVANCED_04.md) · [5차 계획](FIFTH_ADVANCED_PLAN.md) · [로컬 예산](RESOURCE_BUDGET.md)

**목표는 방문자가 설치 없이 90초 안에 실험의 질문과 결과를 확인하고, 기여자가 같은 결과를 자신의 변경에서도 검증할 수 있게 하는 것이다.** 공개 데모는 평가 기록과 판정을 재생하고, 여섯 정책은 임의 시드로 브라우저에서 실행한다. PPO 두 종류는 로컬 가중치를 추가하면 직접 실행할 수 있다. 다른 정책을 직접 실행할 때는 [Pygame 빠른 시작](../README.md)을 사용한다.

## 1. 출발점과 완료 기준

| 영역 | 현재 확인한 상태 | 완료 증거 |
|---|---|---|
| 자동 검증 | 공개 저장소의 기본 브랜치는 main이고 .github에는 PR 양식만 있다. | 실제 PR에서 검사가 실행되고 의도적으로 틀린 테스트를 탐지한 뒤 수정한 커밋이 통과한다. |
| 재현성 | Python 3.12 새 클론에서 1,209개 통과, 로컬 ADV-07 원본을 요구하는 감사 테스트 1개 제외. 원본이 있는 Mac에서 1,210개 통과 | 실패 0건, 제외 사유와 대상 공개. 테스트 개수는 기준선이며 새 테스트 추가를 허용한다. |
| 공개 시연 | [비교 영상](demo/overview.mp4)과 [전략 실험실](demo/si07.html)이 있으나 HTML은 내려받아야 체험할 수 있다. | README에서 한 번에 열리는 공개 주소, 모바일·데스크톱 확인 기록, 원본 실험 링크와 오프라인 대안 |
| 운영 비용 | 외부 서비스 예산 0원 | 유료 실행기·모델 API·별도 서버 없이 실행. 사용 시간과 산출물 크기 기록 |

## 2. 구현 순서

| 단계 | 구현할 일 | 검증과 다음 단계 진입 조건 |
|---|---|---|
| CI-01 · 환경 고정 | 깨끗한 체크아웃에서 Python 3.12, uv, uv.lock, viewer 옵션을 사용한다. 아래 명령과 제외 조건을 로컬에서 먼저 점검한다. | 기존 runs 디렉터리 없이 성공. Linux와 macOS 차이는 원인을 기록하고 입력·출력 계약을 유지한다. |
| CI-02 · PR 검사 | .github/workflows/ci.yml에 main·develop 대상 PR, 두 브랜치 push, 수동 실행을 구성한다. 표준 Ubuntu 실행기 하나에서 정적 검사 후 테스트를 순서대로 실행한다. | 진단용 브랜치에서 실패와 복구를 확인한다. 의도적 실패는 병합하지 않는다. 동일 PR의 오래된 검사는 취소한다. |
| CI-03 · 재현 검사 | 시드 42 한 판을 임시 경로에 기록한 뒤 replay로 전체 틱을 검증한다. SI·MM 예제, 문서 링크·정적 자산, 비교 뷰어 키 입력을 검사한다. | 체크섬 변경, 누락된 자산, 예상 밖 테스트 제외를 각각 탐지한다. 원본 파일을 지우는 시험은 임시 사본에서만 한다. |
| CI-04 · 데모 첫 화면 | docs/demo/index.html을 만들고 기존 GIF·영상·전략 실험실을 연결한다. 아래 90초 동선에 맞춰 모바일 레이아웃, 키보드 조작, 자막 또는 텍스트 설명을 준비한다. | 375px와 1280px 화면에서 가로 잘림 없이 주요 기능을 쓸 수 있다. 음소거 상태에서도 판단 근거가 보인다. |
| CI-04.1 · 플레이그라운드 확장 | 양쪽 정책과 비교 질문을 선택하고, 같은 맵·시드에서 판단과 행동을 틱마다 대조한다. | 아래 P0–P2 기준과 모바일·데스크톱 검증을 통과한다. |
| CI-05 · 공개 배포 | 검증된 main 커밋에서 허용된 정적 파일만 모아 GitHub Pages에 배포한다. PR에서는 빌드와 검사까지만 수행한다. | 로그인하지 않은 브라우저로 배포 주소와 하위 페이지 직접 접속, 새로고침, 영상·링크·콘솔 오류를 확인한다. |
| CI-06 · 인수 및 기록 | README에 실제 주소와 CI 상태 배지를 추가하고 docs/ADVANCED_04_5.md에 결과를 작성한다. 5차 데모를 추가할 자리를 정한다. | 연속 3회 정상 실행의 소요 시간과 제외 사유, 공개 URL, 배포 커밋, 실패·복구 증거를 남긴다. |

## 3. 검사 계약과 비용

저장소 루트에서 uv 0.13.15로 `sh scripts/ci.sh`를 실행한다. [CI-01](experiments/35-ci-environment.md)에서 아래 검사를 한 명령으로 묶었다. CI-02 워크플로도 같은 스크립트를 호출한다. CI-03의 자산 검사는 정적 검사 직후 실행하며 리플레이와 뷰어 검사는 pytest에 포함한다.

```sh
uv sync --locked --python 3.12 --extra viewer
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen mypy
uv run --frozen python scripts/ci_assets.py
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run --frozen pytest -q -rs --junitxml=ci-results.xml
uv run --frozen python scripts/ci_report.py ci-results.xml
uv run --frozen python scripts/ci_demo.py --check --browser
uv run --frozen python scripts/ppo_replay.py --check
uv run --frozen python scripts/si_demo.py --check
uv run --frozen python scripts/mm_demo.py --check
```

- **필수 검사**는 위 명령으로 실행한다. 브라우저 대조에는 Node.js가 필요하다. Node.js가 없는 로컬에서는 scripts/ci.sh가 Python 기록만 검사한다. mypy의 현재 범위는 src/mas_sandbox다. JUnit 결과에서 [ADV-07 감사](../tests/unit/test_si_audit.py)의 로컬 원본 부재만 예외로 허용한다. 새 제외나 수집 실패를 성공으로 처리하지 않는다.
- **실행 검증**은 [README](../README.md)의 시드 42, greedy·frontier_memory_greedy·planner 순서를 고정한다. 현재 160틱, 두 번째 에이전트 70점이다. 정책 순서나 판정 규칙 변경 시 기존 기록과 차이를 검토한 뒤 기대값을 갱신한다. 가상 화면 검사와 실제 브라우저의 시각 점검은 별도로 기록한다.
- **로컬 전용 검사**는 실제 Q·PPO 체크포인트 로드, Ollama 호출, [MM-07 복원](experiments/33-mm-backup.md), 대규모 부하 실험이다. CI용 예제로 원본 검증 성공을 대신 표기하지 않는다.
- **운영 목표**는 정상 실행 중앙값 10분 이내, 작업당 제한 20분이다. 초과하면 설치와 테스트 시간을 나눠 측정하고 uv 캐시를 조정한다. 검사 범위 축소는 근거를 먼저 남긴다. 외부 서비스 비용이 발생하는 설정은 사용하지 않는다.

## 4. 공개 데모 구성

| 시간 | 방문자가 할 일 | 보여 줄 근거 |
|---|---|---|
| 0~20초 | 두 팀이 같은 맵에서 갈라지는 장면 보기 | [시드 9000 영상](demo/README.md)의 70 대 180점과 [600판 전체 결과](experiments/09-benchmark.md)를 구분한다. |
| 20~45초 | 새 위치에서 실패한 정책과 개선한 정책 비교 | [5×5 보류 평가](experiments/19-tiny.md)에서 절대 좌표와 단일 배치 11.48%, 상대 관측과 다양한 배치 87.52%를 보여 준다. 20×20 영상에는 별도 실험임을 표시한다. |
| 45~70초 | 전략 실험실에서 기각 사유를 열고 이전 버전 미리보기 | [F-11 4회차](experiments/26-si-demo.md)의 총점 상승과 특정 지형의 하락을 함께 보여 준다. 적응형 검색의 우위가 입증되지 않았음을 명시한다. |
| 70~90초 | 저장 실패 복구와 검증 방법 확인 | [합성 시연](experiments/34-mm-demo.md), [로컬 모델 복원](experiments/33-mm-backup.md), [리뷰 후 재측정](REVIEW_MM08.md)을 구분하고 실행 명령으로 연결한다. |

기존 si07.html의 상대 Markdown 링크는 공개 빌드에서 GitHub 원문으로 연결한다. 프로젝트 하위 경로에서도 동작하도록 상대 자산 경로를 사용한다. 첫 화면은 포스터를 먼저 보여 주고 영상은 요청 시 불러온다. 정적 데이터의 출처와 측정 시점을 표시한다.

### CI-04.1 · 플레이그라운드 확장

첫 비교는 Greedy와 기본 FM으로 시작한다. 사용자가 같은 시드에서 정책만 바꿔 보고, 점수 차이가 생긴 시점으로 돌아갈 수 있게 한다. 기존 기본 FM과 실패 기반 FM의 비교와 반례도 유지한다.

| 단계 | 구현 | 완료 기준 |
|---|---|---|
| P0 | Greedy, 기본 FM, 실패 기반 FM, 진화 FM, 자기개선 FM 양쪽 자유 선택과 추천 프리셋 | 두 팀이 동일한 초기 상태를 사용한다. 동결한 매개변수의 출처와 학습 시드를 명시하고 새 경기와 과거 통계를 분리한다. |
| P1 | Planner, 에이전트별 시야와 관측 이력, 틱별 행동과 이유 | 선택한 에이전트의 관측과 다음 행동, 충돌로 인한 대기를 확인한다. Python의 여섯 정책과 브라우저의 프레임을 대조한다. |
| P2 | 방문 기억 PPO와 귀환 규칙 결합 PPO, 개입 시점 이동 | 공개 페이지에서 실제 평가 기록을 제공한다. 로컬 가중치를 브라우저에서 읽으면 임의 시드로 추론한다. 공개 산출물에 가중치를 넣지 않고 확률 표본 추출 기록과 최대 확률 행동 시연을 구분한다. |

5×5 Q-Learning은 단일 에이전트 실험이므로 기존 일반화 섹션에서 다룬다. 신규 정책은 배포 전 CI-05의 허용 목록과 검사에 포함한다.

## 5. 배포 경계와 실패 대응

- PR 코드는 읽기 권한으로 검사한다. 배포는 동일 SHA의 검사를 통과한 main push에 한정하고 배포 작업에만 `pages: write`, `id-token: write`를 부여한다. 외부 액션은 검토한 커밋 SHA로 고정한다. 배포 중 뒤늦게 끝난 오래된 빌드가 최신판을 덮지 않도록 순서를 확인한다.
- 공개 파일은 HTML·CSS·JS와 명시한 이미지·영상·요약 데이터로 제한한다. 저장소 전체, runs, DB, 가중치, 로컬 경로, 환경 변수, 원본 응답 로그를 업로드하지 않는다. 빌드 파일 목록과 크기를 검사한다.
- 배포 실패 시 직전 정상 공개본을 유지한다. 배포 후 이상이 있으면 정상 버전의 정적 파일을 복원한 커밋으로 검사와 배포를 다시 수행한다. Pages를 사용할 수 없으면 로컬 시연과 저장소 영상을 유지하고 공개 배포는 미달로 표시한다.
- 5차는 CI-03 통과 후 실험 구현을 시작할 수 있다. 공개 페이지 일정과 무관하게 시뮬레이션 검증을 진행하되 데모 통합은 CI-05 이후에 한다.

구현 전 [Actions 과금 기준](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [Pages 배포 절차](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), [워크플로 보안 지침](https://docs.github.com/en/actions/reference/security/secure-use)을 다시 확인한다.
