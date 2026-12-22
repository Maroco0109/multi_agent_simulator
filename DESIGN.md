# Design

## Source of truth
Active · 2026-12-22 · [공개 데모](docs/demo/index.html)와 [전략 실험실](docs/demo/si07.html). [CI-04 계획](docs/FOURTH_HALF_ADVANCED_PLAN.md), [경기 기록](docs/demo/README.md), [SI-07](docs/experiments/26-si-demo.md)을 기준으로 한다.

## Brand
게임 AI 실험을 직접 확인하는 작은 연구실. 실제 경로와 측정값을 앞에 두고 홍보성 순위는 피한다.

## Product goals
설치 없이 90초 안에 경기 하나와 전체 평가를 구분하고 근거를 찾는다. 브라우저에서 재학습하지 않는다.

## Personas and jobs
채용 담당자는 전략 차이를 빠르게 보고, 개발자는 시드와 평가 조건을 확인한 뒤 코드를 재현한다.

## Information architecture
경기 비교 → 일반화 → 전략 실험실 → 복구 검증 순으로 이동한다. 실험실에는 비교 화면으로 돌아오는 링크를 둔다.

## Design principles
두 전략에 같은 지도·시계·색상 규칙을 적용한다. 장면이 바뀌어도 원본 기록은 보존한다.

## Visual language
기존 실험실의 짙은 남색 바탕, 민트색 강조, 흰색 본문과 시스템 글꼴을 사용한다. 숫자는 고정 폭으로 정렬한다. 8px 단위 여백과 가는 경계선으로 비교 영역을 구분한다. 지도는 녹화된 틱에서만 그린다.

## Components
데모 스타일은 demo.css에서 관리한다. 지도 두 개와 공통 시간 조절기, 실험별 비교표, 상세 자료 링크를 사용한다. 기존 실험실의 회차 선택·롤백 동작은 유지한다.

## Accessibility
WCAG AA 대비를 목표로 한다. 색상과 번호를 병기하고 포커스를 표시한다. 자동 재생 없이 키보드와 터치를 지원하고 영상에는 설명을 제공한다.

## Responsive behavior
375px에서 두 지도의 상태를 같은 시점에 볼 수 있도록 부가 정보를 아래로 옮긴다. 1280px에서는 지도와 에이전트 상태를 나란히 놓는다. 주요 동작을 호버에 의존시키지 않는다.

## Interaction states
처음에는 정지한 비교 장면이다. 종료 후 다시 시작할 수 있다. JS나 데이터가 없을 때는 설명과 원본 영상을 제공한다. 영상은 사용자 요청 시 불러온다.

## Content voice
한국어로 행동과 원인을 먼저 설명한다. 한 판, 전체 집계, 합성 실험을 명시한다.

## Implementation constraints
빌드나 CDN 없이 저장소의 상대 경로에서 동작한다. 측정 근거는 GitHub 원문으로 연결한다. 로컬 파일과 웹 하위 경로에서 키보드·화면 폭·영상 재생을 확인한다.

## Open questions
- [ ] CI-05 담당자가 Pages의 실제 공개 주소를 확인하고 README 연결 시 반영한다.
