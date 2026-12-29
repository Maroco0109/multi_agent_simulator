# Multi-Agent Simulation Sandbox

[![main CI](https://github.com/Maroco0109/multi_agent_simulator/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/Maroco0109/multi_agent_simulator/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)

**[브라우저에서 플레이그라운드 열기](https://maroco0109.github.io/multi_agent_simulator/)** · [자기개선 실험실](https://maroco0109.github.io/multi_agent_simulator/si07.html) · [오프라인 실행 안내](docs/demo/README.md)

**시야가 제한된 에이전트는 언제 탐색을 멈추고 출구로 돌아가야 할까?** 세 에이전트가 에너지를 소모하며 전리품을 모으는 Python 시뮬레이터다. 탈출해야 기본 20점과 전리품당 10점을 얻는다. 같은 맵과 시드에서 규칙 기반 정책, 강화학습, 로컬 LLM을 이용한 전략 자기개선을 비교한다.

[![같은 맵에서 기본 전략과 실패 기록으로 조정한 전략을 비교하는 장면](docs/demo/preview.gif)](docs/demo/overview.mp4)

## 데모 따라가기

1. **같은 경기 비교**에서 분기형 시드 `610200`의 85틱을 연다. 2번 에이전트의 86번째 명령은 기본 FM에서 북쪽, 자기개선 F-11에서 서쪽이다. **+1틱**으로 처리 결과를 보고 **최종 결과**에서 이 경기의 150점 동점을 확인한다. 상대를 방문 기억 PPO로 바꾸고 **팀의 첫 차이**를 누르면 0틱으로 이동한다.
2. **시드로 직접 실행**에서 ‘실패 기반 개선’, 분기형, `42`를 적용하고 0틱부터 관찰한다. 이 경기의 점수는 기본 FM 160점, 실패 기반 FM 120점이다. 여섯 정책은 브라우저가 바로 계산한다. 동봉된 PPO 경기와 귀환 규칙 개입 13건은 저장 기록을 재생하며, 새 시드의 PPO 직접 추론에는 [로컬 가중치](docs/experiments/40-playground.md#ppo-기록과-직접-추론)가 필요하다.
3. **전체 평가**에서 집계 조건을 확인한다. [2차 강화학습 평가](docs/experiments/19-final.md)는 새 20×20 배치 45개에서 PPO와 기존 정책을 비교했다. [3차 전략 평가](docs/experiments/25-si-final.md)에서는 적응형 검색과 유사 검색이 같은 최종 전략에 도달해 미사용 배치 60개에서 모두 동점이었다. 각 결과의 해석 범위는 해당 배치·정책·탐색 예산이다.
4. **공동 운송**은 로컬 `docs/demo/index.html`의 ‘같은 화물, 다른 경로’에서 ‘정상 · 71틱 방향 분기’와 ‘이탈 · 43틱 배정 발신’을 누른다. 로컬 `docs/demo/co08.html`을 직접 열어도 된다. GitHub에서 [정상 71틱](docs/demo/co08.html#normal-71)과 [이탈 43틱](docs/demo/co08.html#dropout-43) 링크는 HTML 소스를 연다. [전체 평가](docs/experiments/42-co07-final.md)의 정상 60쌍에서는 제한 통신이 배송 성공률을 6.7%에서 26.7%로 높였고, 이탈 후 재배정의 이점은 확인되지 않았다. 두 장면은 [28초 영상](docs/demo/co08.mp4)에도 있다.

공개 주소와 기본 클론은 각각 마지막 배포와 기본 브랜치의 버전을 제공한다. 미게시 기능을 보려면 해당 파일이 있는 작업본에서 `docs/demo/index.html`을 직접 연다. 필요한 파일을 받은 뒤에는 인터넷 없이 재생할 수 있다. 파일 열기가 제한된 환경에서는 [오프라인 안내의 로컬 서버](docs/demo/README.md#브라우저에서-열기)를 사용한다.

[로컬 검증 기록](docs/PORTFOLIO_VERIFICATION.md) · [6차 연구 계획](docs/SIXTH_ADVANCED_PLAN.md)

## 직접 실행하기

Git과 [uv](https://docs.astral.sh/uv/)를 준비한다. 아래 명령은 저장소 루트에서 Python 3.12와 잠금 파일에 고정된 패키지를 사용한다. 첫 설치에는 인터넷이 필요하다. 기본 시뮬레이션과 테스트에는 GPU, API 키, 학습 가중치, 로컬 LLM이 필요 없다.

```sh
git clone https://github.com/Maroco0109/multi_agent_simulator.git
cd multi_agent_simulator
uv sync --locked --python 3.12 --extra viewer
```

### Pygame으로 한 판 실행

그래픽 화면이 있는 환경에서 실행하고 창이 열리면 **Space**를 누른다. 1번은 Greedy, 2번은 미탐색 경계와 출구를 기억하는 정책(FM), 3번은 Planner다.

```sh
uv run --frozen --extra viewer python -m mas_sandbox run --scenario resource_race --seed 42 --policies greedy,frontier_memory_greedy,planner --view
```

| 키 | 동작 |
|---|---|
| Space / → | 재생·일시정지 / 한 틱 진행 |
| 1·2·3 / V | 에이전트 선택 / 선택한 에이전트의 시야 보기 |
| + / − | 재생 속도 조절 |
| R / Esc | 같은 시드로 다시 시작 / 종료 |

**2번을 따라가 보자.** 이 조합에서는 2번만 전리품 5개를 들고 탈출해 70점을 얻고 160틱에 끝난다. `--seed`를 바꾸면 다른 초기 배치에서 관찰할 수 있다. 이 한 판으로 정책의 우열을 판단하기는 어렵다.

같은 맵에서 두 팀의 행동을 나란히 보려면 아래 명령으로 동봉된 평가 시드 9000의 기록을 연다. Space로 재생하고 F로 다음 실패 시점에 멈춘다.

```sh
uv run --frozen --extra viewer python scripts/compare.py
```

### 기록과 테스트

실시간 `--view` 실행은 기록을 남기지 않는다. 기록하려면 아래 명령으로 화면 없이 실행한다. 마지막 줄에 출력된 `runs/...` 경로로 아래의 `RUN_DIR`을 바꾼다.

```sh
uv run --frozen python -m mas_sandbox run --scenario resource_race --seed 42 --policies greedy,frontier_memory_greedy,planner
uv run --frozen python -m mas_sandbox replay RUN_DIR
uv run --frozen --extra viewer python -m mas_sandbox replay RUN_DIR --view
```

두 번째 명령은 초기 상태와 매 틱의 체크섬을 검증한다. 세 번째 명령은 기록을 화면에 재생한다. 전체 자동 테스트와 장기 기억 복구 시연은 다음과 같이 실행한다.

```sh
uv run --frozen pytest -q
uv run --frozen python scripts/mm_demo.py --check
```

새 클론에서는 로컬 ADV-07 실험 기록이 필요한 감사 테스트 1개를 건너뛴다. [실행 옵션과 Python 예제](docs/USAGE.md)에서 기록 형식과 실험 설정을 확인할 수 있다.

GitHub Actions와 같은 검사는 uv 0.13.15와 Node.js가 있는 환경에서 `sh scripts/ci.sh`로 실행한다. [CI와 공개 데모 검증 결과](docs/ADVANCED_04_5.md)에 검사 범위와 제외 조건을 정리했다.

## 실험 과정과 결과

먼저 동시 행동과 충돌을 처리하는 엔진, 시드 기반 실행, 리플레이를 구현했다. [기준 실험](docs/EXPERIMENTS.md)에서 같은 정책을 쓰는 3인 팀을 30개 시드로 비교했다. team_score 평균 Greedy 13.33 대 Random 0.67, 탈출률 8.9% 대 1.1%였다. Greedy 기준 8승 21무 1패, 부호 검정 p = 0.039였다. 두 팀 모두 탈출률이 낮아 탐색과 귀환을 분리해 실험했다.

```sh
uv run python -m mas_sandbox experiment --config configs/experiments/e01_baseline.toml
```

| 단계별 보고서 | 질문과 주요 결과 |
|---|---|
| [1차 · 정책 비교](docs/ADVANCED_01.md) | 10종을 600판 비교했다. 실패 기록으로 조정한 규칙이 평균 155.22점으로 가장 높았지만 진화 탐색과의 차이는 불확실했다. |
| [2차 · 강화학습 일반화](docs/ADVANCED_02.md) | 새로운 5×5 배치에서 한 곳의 절대 좌표를 학습한 Q 정책은 11.48%, 상대 관측과 100개 배치로 학습한 정책은 87.52%가 탈출했다. |
| [3차 · 전략 자기개선](docs/ADVANCED_03.md) | 과거 경험을 고르는 방식을 바꿨다. 적응형 검색과 유사 검색은 최종 60개 배치에서 모두 동점이었다. |
| [4차 · 모델 관리와 장기 기억](docs/ADVANCED_04.md) | SQLite로 기존 결정 180건을 재현했다. 복원한 Q 모델 40개와 PPO 모델 15개를 다시 불러오는 데 성공했다. |
| [4.5차 · CI와 공개 데모](docs/ADVANCED_04_5.md) | 브라우저와 Python에서 15,833개 팀 프레임을 대조했다. 검사를 통과한 main의 정적 파일만 공개한다. |
| [5차 · 협력과 제한 통신](docs/ADVANCED_05.md) | 정상 60쌍에서 제한 통신으로 배송 성공률이 6.7%에서 26.7%로 올랐다. 이탈 시 재배정 효과는 확인되지 않았다. |

단계별 맵과 평가 조건이 다르므로 각 보고서 안에서 같은 조건끼리 비교한다. 대규모 학습과 실제 모델 복원에 쓰인 로컬 가중치는 저장소에 포함하지 않는다.
