# 4.5차 고도화 · CI 자동화와 공개 플레이그라운드

[프로젝트 개요](../README.md) · [계획](FOURTH_HALF_ADVANCED_PLAN.md) · [플레이그라운드](https://maroco0109.github.io/multi_agent_simulator/) · [전략 실험실](https://maroco0109.github.io/multi_agent_simulator/si07.html)

## 1. 목적

방문자는 설치 없이 같은 시드에서 정책을 바꾸고 어떤 판단이 결과를 갈랐는지 확인할 수 있어야 한다. 기여자는 로컬 학습 자료 없이도 변경을 검증할 수 있어야 한다. 이를 위해 브라우저에서 실행하는 정책을 Python과 대조하고, 검사를 통과한 main 커밋의 파일만 배포하도록 했다.

## 2. 작업과 결과

### 첫 90초에 확인할 것

1. **정책 비교**에서 ‘실패 기반 개선’을 선택하고 순환형 시드 9000의 56틱과 120틱을 비교한다. 같은 조건의 최종 점수는 기본 FM 70점, 실패 기반 FM 180점이다. 분기형 시드 42에서는 각각 160점과 120점으로 순서가 바뀐다. [전체 평가](experiments/09-benchmark.md)와 개별 경기는 구분한다.
2. **PPO 개입 기록**에서 ‘다음 개입’을 누르면 [평가 경기](experiments/19-final.md)에서 귀환 규칙이 신경망의 제안을 바꾼 13개 장면을 순회한다. 첫 장면은 78틱의 행동을 결정하기 직전이다. [플레이그라운드 가이드](experiments/40-playground.md)에 임의 시드와 로컬 가중치 사용법을 정리했다.
3. **전략 실험실**에서 F-11의 4회차를 확인한다. 검증 총점은 180점 올랐지만 방 지형에서 허용한 하락폭을 넘어 기각됐다. 9회차에서는 v3에서 v2로 돌아간 뒤 원본을 복원할 수 있다. [최종 평가](experiments/25-si-final.md)에서 적응형 검색의 우위는 확인되지 않았다.

### 연속 실행 시간

2026년 12월 22일 develop의 연속 push 세 건을 측정했다. 첫 열의 링크에서 원본 로그를 확인할 수 있다. 검사 시간은 Ubuntu의 Python 3.12 checks 작업 시작부터 종료까지로 설치와 검증을 포함한다. 전체 시간은 워크플로 생성부터 종료까지로 대기 시간도 포함한다. PR과 main 배포는 이 표에 합산하지 않았다.

| 실행 | 커밋 | 검사 시간 | 전체 시간 | pytest 통과 / 제외 |
|---|---|---:|---:|---:|
| [CI-04](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51006527746) | c151590 | 4분 31초 | 4분 39초 | 1,237 / 1 |
| [CI-05](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51008305405) | 49c7742 | 3분 11초 | 3분 30초 | 1,248 / 1 |
| [CI-04.1](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51010149485) | 6e831bf | 3분 39초 | 3분 46초 | 1,249 / 1 |

**세 번 모두 성공했다.** 검사 시간 중앙값은 3분 39초, 전체 시간 중앙값은 3분 46초로 10분 목표를 충족했다. 세 번의 검사 작업 합계는 11분 21초다. 구현 단계마다 테스트와 정적 파일이 추가되어 동일 버전의 반복 성능 측정으로 해석하지 않는다.

세 실행 모두 로컬 ADV-07 원본이 필요한 [감사 테스트](../tests/unit/test_si_audit.py) 한 건만 제외했다. [JUnit 판정 코드](../scripts/ci_report.py)는 테스트 이름과 사유를 함께 확인한다. 원본이 있으면 이 제외도 허용하지 않는다. [새 클론 검사](experiments/35-ci-environment.md)와 [재현성 검사](experiments/37-ci-reproduction.md)를 같은 스크립트로 실행한다.

### 실패 탐지와 복구

- [진단 PR #67](https://github.com/Maroco0109/multi_agent_simulator/pull/67)에서 의도적으로 추가한 테스트가 [실패](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50998895596)했다. 해당 테스트를 제거하고 다시 푸시했을 때 [중간 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50999559541)은 취소됐고 [최신 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/50999636155)은 통과했다. 진단 PR은 병합하지 않았다.
- [배포 빌더 검사](../tests/unit/test_build_pages.py)는 누락·빈 파일, 링크로 연결한 파일, 용량 초과, 기존 출력 폴더와 공개 목록 밖의 참조를 거부한다. 운영 배포 장애를 의도적으로 발생시키지는 않았다. 배포 후 이상이 있으면 [복구 절차](experiments/39-ci-pages.md)에 따라 직전 정상 파일을 복원한 새 커밋을 검증한다.

## 3. 목표 달성 여부

| 목표 | 판정과 근거 |
|---|---|
| PR 자동 검사 | 달성. [병합 PR #68](https://github.com/Maroco0109/multi_agent_simulator/pull/68)의 [PR 검사](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51010325541)는 3분 51초에 성공했다. PR에서는 빌드까지만 실행했다. |
| 재현성 | 달성. 공개 실행에서 허용된 감사 한 건만 제외했다. 해당 원본이 있는 Mac에서는 1,250건이 모두 통과했다. |
| 운영 시간과 비용 | 시간 목표 달성. 표준 Ubuntu 실행기와 정적 호스팅으로 구성하고 유료 실행기, 외부 모델 API, 별도 서버를 사용하지 않았다. 청구서 기준 금액은 측정하지 않았다. |
| 공개 시연 | 달성. [플레이그라운드](https://maroco0109.github.io/multi_agent_simulator/)와 [전략 실험실](https://maroco0109.github.io/multi_agent_simulator/si07.html)을 로그인 없이 검증했다. |

2026년 12월 22일 [main 배포 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51011110402)에서 커밋 `64f3649`의 검사 작업은 3분 40초, 배포 작업은 9초가 걸렸다. Ubuntu에서 1,249건이 통과하고 ADV-07 감사 한 건이 제외됐다. 공개 파일 19개(4,016,486바이트)가 로컬 빌드와 모두 일치했다. 두 화면의 GitHub 링크 12개는 모두 HTTP 200으로 응답했다. 아래 Chrome 점검을 375px·1280px에서 각각 수행했고 가로 잘림이나 콘솔 오류는 없었다.

### 공개본 확인 방법

[배포 커밋](https://github.com/Maroco0109/multi_agent_simulator/commit/64f3649ba233a8b695aea879be352a3c36a5ff71)과 같은 버전의 저장소 루트에서 다음 명령을 실행한다. 이후 새 버전이 배포되면 해당 버전으로 맞춘다. 원본 실험 로그와 가중치는 필요 없다.

```sh
set -eu
root=$(mktemp -d)
uv run --frozen python scripts/build_pages.py "$root/site"
for file in "$root/site/"*; do
    curl -fsSL "https://maroco0109.github.io/multi_agent_simulator/${file##*/}" -o "$root/response"
    cmp "$file" "$root/response"
done
```

파일 비교와 별개로 로그인하지 않은 브라우저에서 다음을 확인한다.

- 375px와 1280px에서 첫 화면과 전략 실험실에 직접 접속하고 새로고침한다. 가로 잘림과 콘솔 오류가 없어야 한다.
- 여섯 추천 조합과 양쪽 정책 선택, 시드 변경, 한 틱 이동, 시야 전환, PPO 개입 기록과 자유 비교 복귀를 확인한다.
- 전략 실험실 9회차에서 v3 → v2 → v3 전환을 확인하고 두 경기 영상, 두 비교 영상과 GIF를 연다.

## 4. 한계와 5차 연결

- 공개 사이트에서 임의 시드를 실행하는 기본 정책은 여섯 가지다. 자기개선 FM은 검증을 마친 동결 전략이다. 실제 LLM 호출과 추가 학습은 없다. PPO는 공개 기록을 제공하며, 새 경기는 직접 불러온 가중치로 최대 확률 행동을 고른다.
- 자동 검사는 Python과 JavaScript의 15,833개 팀 프레임을 대조한다. 배포 작업은 두 HTML의 해시를 확인한다. 영상 디코딩과 레이아웃은 별도 브라우저 확인 항목이다.
- [5차 CO-08](FIFTH_ADVANCED_PLAN.md)에서 첫 경기 비교 바로 아래, 일반화 섹션 앞에 **협력 운송**을 배치한다. 동일 시드와 정책에서 통신 유무를 바꾸고, 메시지 송수신 → 역할 재배정 → 행동을 틱별로 연결한다. 성공 사례와 역효과 사례를 함께 제공하고 공동 운송 성공률과 메시지 수·바이트를 표시한다. 기존 탈출 점수와 협력 운송 지표는 분리한다.
