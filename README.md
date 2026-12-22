# Multi-Agent Simulation Sandbox

부분 관측 환경에서 **규칙 기반 정책, 강화학습, LLM 목표 선택과 전략 자기개선**을 비교하는 Python 시뮬레이터다. 에이전트 3명이 제한된 에너지로 전리품을 모으고 출구에 도착해야 점수를 얻는다. 같은 맵과 시드에서 정책을 교체하고, 저장된 행동을 재생해 점수와 실패 시점을 검증한다.

[30초 데모 영상](docs/demo/overview.mp4) · [비교 뷰어 사용법](docs/demo/README.md) · [10종 평가 보고서](docs/experiments/09-benchmark.md) · [600회 원본 데이터](docs/experiments/09-scores.csv)

[![시드 9000에서 기본 FM과 실패 기반 규칙 탐색을 같은 틱으로 비교한 8초 미리보기](docs/demo/preview.gif)](docs/demo/overview.mp4)

### 30초 데모에서 볼 장면

왼쪽은 탐색 경계와 출구를 기억하는 기본 FM, 오른쪽은 과거 실패를 바탕으로 보급·귀환·탐색 기준을 조정한 FM이다. 시드 9000에서 오른쪽은 99틱에 전원 탈출했다. 왼쪽 2번은 120틱에 출구 세 칸 앞에서 에너지를 소진했다. **이 한 판은 70 대 180점**이었고, 전체 평가에서는 두 정책의 평균 점수 차이가 23.22점이었다.

저장소 루트에서 아래 명령을 실행한다. Space로 재생하고 2번 키로 시야를 선택한 뒤 F로 다음 실패 지점에 멈출 수 있다. 동봉한 40개 기록은 로컬 LLM이나 학습 환경 없이 재생할 수 있다.

```sh
uv run --frozen --extra viewer python scripts/compare.py
```

### 모델 버전과 SQLite 장기 기억 시연

[4차 고도화 시연 가이드](docs/experiments/34-mm-demo.md) · [공개 결과](docs/experiments/34-mm-demo.json) · [실제 모델 복원 실험](docs/experiments/33-mm-backup.md) · [4차까지 코드 리뷰](docs/REVIEW_MM08.md)

Python 3.12 이상에서 합성 전략 4회분을 실행한다. 왜 가장 최근 기록 대신 2회차 실패를 검색했는지, 응답 저장 후 중단해도 중복 요청이 없는지, 배포 전략을 v2에서 v1로 되돌릴 수 있는지 확인한다. 가중치나 LLM 설치가 필요 없다.

```sh
PYTHONPATH=src python3 scripts/mm_demo.py --check
```

### 10개 정책 중 주요 결과

새 맵 2종과 환경 시드 30개에서 총 600회 평가했다. 각 행은 팀 점수와 개별 에이전트 탈출률, 한 판의 평균 실행 시간이다. 시간에는 시뮬레이션과 추론이 포함된다.

| 정책 | 팀 점수 / 180 | 탈출률 | 평균 실행 시간 |
|---|---:|---:|---:|
| 실패 기반 규칙 탐색 | 155.22 | 88.5% | 33.3ms |
| 진화 탐색 | 150.67 | 85.6% | 34.0ms |
| 기본 FM | 132.00 | 78.9% | 27.9ms |
| LLM 목표 선택 | 117.33 | 70.0% | 3,817.7ms |
| LLM 전략 자기개선 | 115.33 | 62.2% | 37.7ms |
| PPO 강화학습 | 30.33 | 32.6% | 21.4ms |

실패 기반 규칙과 진화 탐색의 평균 차이는 4.56점이며 95% 구간은 −4.44~+13.00점이다. 온라인 LLM은 플레이 중 목표를 선택한다. 자기개선 방식은 플레이 전에 전략을 고정하므로 실행 중 모델 호출이 없다. PPO 수치는 ADV-04의 v1 모델을 10만 틱 학습한 결과다. 새 학습은 남은 시간을 관측하고 게임 마감 시 미래 가치를 0으로 처리하는 [v2 방식](docs/design/F16-rl.md)을 사용한다. [RL-08의 PPO v2 10만 틱 평가](docs/experiments/16-ppo.md)에서 기본 구조의 새 배치는 44.33점, 방 구조는 11.56점이었다.

## 문제

규칙 기반, 계획 기반, LLM, 강화학습 Agent를 "같은 조건"에서 비교하려면 환경이 결정론적이어야 하고, 각 Agent가 자기 시야 밖 정보를 얻지 못해야 하며, 모든 실행을 다시 검증할 수 있어야 한다. 게임 엔진을 그대로 쓰면 이 세 조건을 통제하기 어렵다. 이 프로젝트는 게임과 비슷한 환경을 직접 만들어 실험 장치로 쓰는 것이 목적이다.

## 설계 원칙

- 시뮬레이션 코어는 UI·네트워크·LLM·DB 없이 표준 라이브러리만으로 동작하는 순수 상태 전이로 만든다.
- 모든 Agent는 같은 Tick 시작 스냅샷에서 자기 시야만 담은 불변 관측을 받고, 행동은 엔진이 동시에 검증·충돌 해소한다.
- 시드 파생과 난수를 직접 구현하고 Tick마다 상태 체크섬을 남겨, 기록만으로 엔진을 다시 돌려 검증하는 리플레이를 지원한다.
- Headless 실행과 반복 실험(시드 × 정책 배치 × 좌석 교대)을 먼저 만들고, Pygame Viewer는 관찰 도구로 나중에 붙였다. Viewer는 Pygame을 모르는 컨트롤러와 그리기만 하는 렌더러로 나눠, 화면 없이도 "Viewer로 본 실행 = Headless 실행"을 테스트한다. Pygame은 optional 의존성이다.
- 패키지 관리는 uv, 코드는 src 레이아웃(`src/mas_sandbox`)이다. pytest·Ruff·mypy(strict) 설정은 `pyproject.toml` 한곳에 두고, 의존성은 `uv.lock`으로 고정한다.

설계 문서: [docs/PLAN.md](docs/PLAN.md)(명세와 기능 목록), [docs/design/](docs/design/)(기능별 설계, 세부 결정, 계획 검토 결과).

[3차 고도화 계획 — 경험 기반 전략 자기개선](docs/THIRD_ADVANCED_PLAN.md) · [4차 고도화 계획 — 모델 관리와 SQLite 장기 기억](docs/FOURTH_ADVANCED_PLAN.md)

## 결과

### SI-07 — 경험 검색을 바꾼 전략 자기개선 실험

[3차까지 코드 리뷰와 학습 저장본](docs/REVIEW_SI07.md) · [90초 시연과 재현 가이드](docs/experiments/26-si-demo.md) · [상승 영상](docs/demo/si07-success.mp4) · [하락 영상](docs/demo/si07-failure.mp4) · [최종 평가](docs/experiments/25-si-final.md)

저장소를 내려받아 [전략 실험실](docs/demo/si07.html)을 브라우저에서 연다. 모델 없이 제안 180건의 채택·기각과 이전 버전 복원을 살펴볼 수 있다. 동결한 19개 전략을 1,140판 평가한 결과, 적응형 검색과 유사 검색은 60개 배치 모두 동점이었다. 무작위 탐색 대비 평균 차이는 +0.33점으로 95% 구간은 −0.72~+1.44점이었다.

### RL-11 — 새 배치에서 일반화 검증

[2차 고도화 코드 리뷰와 실험 해석의 한계](docs/REVIEW_RL11.md)

[5×5 최종 평가](docs/experiments/19-tiny.md)에서 원본 한 곳의 절대 좌표로 학습한 Q 정책은 11.48%, 상대 관측과 100개 배치로 학습한 정책은 87.52%의 탈출률을 기록했다. 첫 방문 보상 후보는 90.20%였다.

[20×20 정책 16종 비교](docs/experiments/19-final.md)에서 방문 기억 PPO에 조건부 귀환을 추가하자 45개 배치의 평균 팀 점수가 32.59점에서 42.81점으로 올랐다. [18초 비교 영상](docs/demo/rl11.mp4)은 같은 맵에서 전원 소진과 전원 탈출로 갈린 사례다.

[RL-09 PPO 기억 실험](docs/experiments/17-memory.md)에서 방 구조의 출구 발견은 270명 중 71명에서 84명으로 늘었지만, 발견 후 미도착도 31명에서 51명으로 늘었다. 전체 탈출률은 14.81%에서 12.22%로 낮아졌다.

[2차 고도화 계획 — 강화학습 에이전트의 일반화 검증](docs/SECOND_ADVANCED_PLAN.md)

### ADV-08 — 정책 10종 통합 벤치마크

새 평가 맵 두 개에서 동종 3인 팀으로 600회 실행했다. 실패 기반 규칙 탐색은 평균 155.22점, 진화 탐색은 150.67점이었다. 두 방법의 차이는 통계적으로 뚜렷하지 않았다. 온라인 LLM 목표 선택은 117.33점으로 Planner보다 13점 높았지만 한 판에 평균 3.82초가 걸렸다. [시간 제한별 결과와 재현 방법](docs/experiments/09-benchmark.md)

### ADV-07 — 로컬 LLM의 전략 자기개선

EXAONE이 고른 귀환 기준을 적용하자 병목 맵의 평균 팀 점수는 112.33점에서 121.33점으로 올랐다. 전략을 고정한 뒤 방 구조 맵에서 평가한 결과는 기본 108점, EXAONE 105점, 무작위 탐색 123점이었다. [채택·롤백 이력과 평가 결과](docs/experiments/08-improvement.md)

### ADV-06 — 로컬 LLM 목표 선택

방 구조 맵 5개에서 1번 에이전트는 Planner로 2회, EXAONE·Qwen·Gemma와 각각 조합했을 때 3회 탈출했다. 세 모델 모두 같은 맵에서 한 번 더 탈출했다. [호출 비용과 시드별 해석, 재현 방법](docs/experiments/07-local-llm.md)

### ADV-05 — 진화 연산과 실패 규칙

방 구조 맵의 평균 팀 점수는 기본 FM 105.33점, 무작위 탐색 113.11점, 진화 연산 123.00점, 실패 규칙 127.56점이었다. 진화와 무작위 탐색의 차이는 검증 시드에 따라 달랐다. [세대별 결과와 재현 방법](docs/experiments/06-evolution.md)

### ADV-04 — 로컬 강화학습

5×5 고정 맵에서 Q-Learning은 학습 후 세 시드 모두 탈출에 성공했다. 20×20 방 구조 맵에서 10만 Tick 학습한 PPO의 평균 팀 점수는 탈출 보상 7.78점, 수집 보상 추가 9.89점으로 Planner의 106.67점보다 낮았다. [학습 설정, 한계와 재현 명령](docs/experiments/05-rl.md)

### E02·E03 — Utility와 Planner

방 구조 검증 맵에서 Planner의 기억과 목표 유지를 켜면 재방문율이 84.7%에서 23.0%로 감소했다. 팀 점수는 Planner 106.67, 탐색과 출구 기억을 결합한 Greedy 105.33이었다. 개발 맵 4개에서는 Greedy 변형이 모두 앞섰다. [실험 결과와 재현 방법](docs/experiments/04-e02-e03.md)

### E01b — 탐색과 출구 기억

기본 맵 30시드에서 Greedy의 탈출률은 8.9%, 출구 기억만 추가하면 14.4%, 경계 탐색만 적용하면 56.7%, 둘을 합치면 76.7%였다. 두 기능을 합친 정책의 판단 p95는 1.26ms였다. [네 개발 맵의 결과와 재현 명령](docs/experiments/03-e01b.md) · [고도화 계획](docs/ADVANCED_PLAN.md)

### E01: Random 대 Greedy

30개 시드에서 team_score 평균 Greedy 13.33 대 Random 0.67, 탈출률 8.9% 대 1.1%로 Greedy가 높았다(같은 시드끼리 8승 21무 1패, 부호 검정 p = 0.039). 다만 Greedy도 91%가 탈출하지 못했다. 수집품은 평균 2.8개 모으지만, 시야 3칸 안에서 탈출구를 찾지 못한 채 에너지가 떨어진다. 표, 관찰, 한계는 [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)에 있다.

```bash
uv run python -m mas_sandbox experiment --config configs/experiments/e01_baseline.toml
```

### 구현한 기능

지금 있는 것:

- F00 부트스트랩: 패키지 골격, CLI(`--help`, `--version`), pytest·Ruff·mypy 설정.
- F01 시뮬레이션 코어의 바탕(`src/mas_sandbox/core/`, 표준 라이브러리만 사용):
  - `models.py`: 불변 상태 모델(`Position`, `Direction`, `GridMap`, `Rules`, `WorldSpec`, `WorldState` 등). 만들 때 Agent를 id 순, 자원을 `(y, x)` 순으로 정렬해 입력 순서가 결과에 닿지 않는다.
  - `rng.py`: `derive_seed`(blake2b 기반 시드 파생)와 `DeterministicRng`(blake2b 카운터, 거절 샘플링). 표준 `random`과 달리 Python 버전이 달라도 같은 수열이 나온다.
  - `canonical.py`: 정규화 JSON과 SHA-256 상태 체크섬. float을 거부하고 Enum은 이름, 좌표는 list로 쓴다.
- F02 첫 시나리오 `resource_race`의 설정과 초기 월드(`src/mas_sandbox/scenarios/`, `configs/`):
  - `maps.py`: ASCII 맵(`#` 벽, `.` 빈칸, `E` 탈출구 후보, `1`~`9` 시작점) 파싱과 검증. 오류는 줄·열을 알려 주고, 시작점·탈출구 후보의 4방향 연결과 자원 칸 수를 확인한다.
  - `config.py`: TOML 설정을 표준 라이브러리 `tomllib`로 읽어 기본값 < 파일 < 덮어쓰기 순으로 합친다. 알 수 없는 키는 경로(`energy.maxx`)를, 범위 위반은 키·값·허용 범위를 담은 오류를 낸다.
  - `resource_race.py`: 시드에서 탈출구(후보 4곳 중 1곳)와 자원(SUPPLY 8칸·LOOT 12칸)을 고르고 Agent를 좌석 시작점에 둔다. 같은 시드면 Python 버전·`PYTHONHASHSEED`와 무관하게 같은 초기 상태 체크섬이 나온다. 점수 = 10 × 확정 수집품 + 20 × 탈출 성공.
  - `configs/resource_race.toml`(기본 설정), `configs/maps/resource_race_01.txt`(20×20 맵, 좌석별 탈출구 후보까지 평균 BFS 거리 17.5 / 17.0 / 17.0).

- F03 행동 검증과 동시 이동 충돌 해소(`src/mas_sandbox/core/`):
  - `actions.py`: 행동(`MOVE`·`COLLECT`·`WAIT`·`EXTRACT`)과 결과 분류(`Outcome` 8가지). `Action.from_dict()`는 알 수 없는 키·타입·방향, 대소문자 차이까지 모두 거절한다(이후 LLM 응답 파싱에 다시 쓴다). 전제조건 판정 `precondition_failure()`는 "한 Agent가 본 스냅샷" 인터페이스(`LocalView`)만 받아서, 엔진과 관측(F04)이 같은 함수로 판정한다.
  - `resolver.py`: Tick 시작 상태 하나를 기준으로 모든 행동을 판정한다. 벽·맵 밖·점유 칸 이동은 실패하고, 같은 빈 칸을 여럿이 노리면 Tick별 우선순위에서 가장 앞선 Agent만 성공한다. Tick 시작 시 점유된 칸으로는 못 들어가므로 위치 교환·연쇄 이동은 별도 코드 없이 막힌다. 행동 맵의 삽입 순서는 결과에 닿지 않는다.

- F04 관측과 정보 격리(`src/mas_sandbox/core/observation.py`):
  - 각 Agent에게 Tick 시작 상태에서 자기 시야(맨해튼 거리 3 이내, 맵 안)만 담은 불변 `Observation`을 만든다. 자기 상태, 보이는 칸·자원, 보이는 다른 ACTIVE Agent의 id·위치, 할 수 있는 행동 목록(`legal_actions`), 공개 규칙(맵 크기, 최대 Tick, 에너지 규칙, 점수 가중치)만 들어간다. 시드, 다른 Agent의 에너지·인벤토리·상태, 시야 밖 탈출구는 넣지 않는다.
  - `Observation`이 F03의 `LocalView`를 직접 구현해서, `legal_actions`는 정책이 받는 바로 그 관측으로 판정한다. 무작위 상태 200개에서 관측 기준 판정과 월드 전체 기준 판정이 모든 Agent·행동에서 같고, 시야 반경 1에서도 같다.
  - 관측에서 닿는 객체는 전부 불변(frozen dataclass, tuple, Enum, 정수·문자열)이라 정책이 관측을 고쳐 월드에 영향을 줄 길이 없다. `to_dict()`는 기록과 이후 LLM 입력용 JSON 구조다.

- F05 Tick 엔진과 종료 규칙(`src/mas_sandbox/core/engine.py`):
  - `step(spec, state, actions)` 하나가 Tick 하나를 처리하는 순수 함수다. 행동 판정(F03) 뒤 Agent마다 ① 행동 효과(이동, 수집 후 에너지 상한 적용, 탈출) ② 에너지 1 소모 ③ 0 이하면 소진 ④ 마지막 Tick이면 시간 초과 순으로 적용한다. 그래서 마지막 에너지 1로도 보급·탈출이 되고, 상태 우선순위는 탈출 > 소진 > 시간 초과다.
  - 충돌 우선순위는 `(collision_seed, Tick, agent_id)`에서 해시로 정하는 Tick별 순열이다. 과거 충돌 이력에 묶이지 않아 아무 Tick이나 따로 다시 계산할 수 있다.
  - 결과(`TickResult`)에는 Agent별 전후 기록(제출·적용 행동, 결과, 위치·에너지·인벤토리), 자원 변화, 우선순위, 새 상태와 체크섬, 종료 여부(`ALL_INACTIVE`·`MAX_TICKS`)가 들어간다. 이후 실행 기록(F08)과 리플레이 검증(F10)이 이 구조를 그대로 쓴다.
  - 행동 맵에 ACTIVE Agent가 빠지거나 비활성 Agent가 들어 있으면 `ValueError`다. 끝난 에피소드, Agent가 벽 위에 있거나 겹친 상태도 거절한다.

- F06 정책 인터페이스와 기준선 정책(`src/mas_sandbox/policies/`):
  - `AgentPolicy`(Protocol)는 `reset(agent_id, seed)`와 `decide(observation) -> PolicyDecision` 두 메서드와 `policy_id`·`version`·`params`(기록용)만 가진다. 정책은 관측만 받고, 엔진·리졸버·시나리오를 import하지 않는다. 이 경계는 import를 AST로 검사하는 테스트와, 새 프로세스에서 정책 패키지만 import했을 때 엔진 모듈이 올라오지 않는지 보는 테스트로 지킨다.
  - `RandomPolicy`: 관측의 `legal_actions` 중 하나를 Agent별 `DeterministicRng`로 고른다.
  - `GreedyPolicy`: 보이는 칸 중 지나갈 수 있는 칸(벽이 아니고 다른 Agent가 없는 칸)에서 BFS를 한 번 돌려, 에너지가 낮으면 보급품, 수집품이 3개 이상이거나 에너지가 아주 낮으면 탈출구, 그 외에는 수집품을 노린다. 목표가 없으면 무작위로 이동한다. 결정마다 `"rule3 LOOT (18,3) d=2"`처럼 고른 규칙과 목표를 남긴다. 임계값(30, 3, 20)은 파라미터다.
  - BFS는 N·E·S·W 순으로 확장하고 먼저 찾은 부모를 유지하며, 같은 거리 목표는 `(y, x)`가 작은 쪽을 고른다. 그래서 같은 관측이면 항상 같은 경로가 나온다.
  - `make_policy("greedy", {"low_energy": 25})` 등록표가 Runner와 실험이 정책을 만드는 입구다. 알 수 없는 정책이나 파라미터는 사용 가능한 목록을 담은 오류다.
  - 초안 맵 30개 시드 × 배치 3가지(90 에피소드)를 엔진에 붙여 돌린 결과, 예외와 불법 행동은 0건이었다. Greedy는 150명 중 32명(21%)이 탈출했고 평균 점수 11.9, Random은 120명 중 2명이 탈출했고 평균 점수 0.3이었다.

- F07 에피소드 Runner와 `run` 명령(`src/mas_sandbox/runner/`, `cli.py`):
  - `EpisodeRunner`가 Tick마다 ① Tick 시작 상태 하나에서 모든 Agent의 관측을 먼저 만들고 ② agent_id 순으로 정책을 부르며 판단 시간을 재고 ③ 엔진을 한 Tick 진행한다. 관측을 전부 만든 뒤에 정책을 부르므로 어떤 정책도 다른 정책의 결정이 반영된 상태를 보지 않는다.
  - 정책이 예외를 던지면 `POLICY_ERROR`, 행동이 아닌 값을 돌려주면 `BAD_RETURN`으로 기록하고 그 Agent는 WAIT을 낸다. 에피소드는 멈추지 않는다. 벽으로 가는 것처럼 형식은 맞지만 실패하는 행동은 fallback이 아니라 엔진의 실패 결과(`BLOCKED_WALL`)로 남는다.
  - Tick마다 결정 기록(요청 행동, 200자로 자른 이유, 메타데이터, fallback, 판단 시간)과 엔진 결과를 묶은 `TickFrame`을 리스너에 넘긴다. 실행 기록(F08)과 관찰 Viewer(F11)는 이 리스너와 `step()`만 쓰면 된다. 관측·엔진·리스너에서 난 예외는 리스너의 `on_error`에 마지막으로 끝난 Tick과 함께 알린 뒤 다시 던진다.
  - `run` 명령은 시나리오·시드·정책 배치를 받아 에피소드를 끝까지 돌리고 Agent별 결과와 최종 체크섬을 출력한다. 정책 수·이름, 시드 형식·범위, 시나리오, 설정 오류는 원인 메시지와 함께 종료 코드 2, 실행 중 오류는 1이다.
  - 같은 시드·정책이면 Tick별 체크섬 열과 점수가 같다. `PYTHONHASHSEED`가 다른 하위 프로세스 두 개에서도 같다. 3 Agent·200 Tick headless 실행은 이 Mac에서 Random 약 21ms, Greedy 약 39ms(PLAN 목표 1초)다.

- F08 실행 기록(`src/mas_sandbox/telemetry/`):
  - 기록기는 Runner 리스너다. 실행 하나를 `runs/<UTC 시각>_<시나리오>_s<시드>/`에 파일 4개로 남긴다. `manifest.json`(설정 최종값, 맵 해시, 시드, 정책 id·버전·파라미터, 엔진 버전, git commit, Python 버전, 실행 상태), `initial_state.json`(격자·규칙·초기 상태와 체크섬), `events.jsonl`(Tick당 한 줄: Agent별 요청·제출·적용 행동, 결과, 전후 위치·에너지·인벤토리, 자원 변화, 그 Tick 뒤 상태와 체크섬, 선택적으로 관측), `summary.json`(종료 이유, Agent별 점수, 실패면 오류와 마지막 Tick).
  - 매 Tick 한 줄을 쓰고 바로 flush해서, 프로세스가 죽어도 마지막으로 끝난 Tick까지 읽을 수 있다. manifest와 요약은 임시 파일에 쓴 뒤 통째로 바꿔 끼워 반쯤 쓴 파일이 보이지 않는다. 엔진 예외나 Ctrl-C로 끝난 실행은 `failed`로 남는다.
  - 같은 시드로 두 번 기록하면 판단 시간(`latency_ns`)만 빼고 events가 바이트 단위로 같다(`PYTHONHASHSEED`가 달라도). 기록된 초기 상태에서 각 줄의 제출 행동으로 엔진을 다시 돌리면 모든 Tick의 체크섬이 같다. 30개 시드 × 정책 배치 3가지 = 90 에피소드를 기록하고 이렇게 다시 돌려 모두 일치했다.
  - 같은 기록 디렉터리가 이미 있으면 덮어쓰지 않고 종료 코드 2다. manifest에는 인증정보나 환경 변수를 넣지 않는다(키 목록을 테스트로 고정).

- F09 지표와 반복 실험(`src/mas_sandbox/telemetry/metrics.py`, `src/mas_sandbox/runner/experiment.py`):
  - 기록된 이벤트에서 Agent·에피소드 지표를 계산해 `summary.json`의 `metrics`에 넣는다. 탈출 여부, 확정 수집품, 점수, 생존 Tick, Invalid·Conflict·Fallback 비율, 판단 시간(평균·p50·p95), 같은 칸 재방문 비율이고 정의는 설계 문서 표 그대로다. 실행 중에도, 저장된 파일에서 다시 계산해도 같은 함수를 쓰므로 값이 같다.
  - `experiment` 명령이 TOML 설정의 시드 목록 × lineup × 좌석 회전(RGG → RGG, GGR, GRG)을 순서대로 돌려 에피소드마다 F08 기록을 남기고, `agents.csv`(Agent × 에피소드), `episodes.csv`, `summary_by_policy.csv`(lineup × 정책별 n·평균·표준편차·중앙값·최솟값·최댓값), `paired.csv`(같은 시드끼리 짝지은 차이, 승/무/패, 정확 부호 검정 p값)로 집계한다.
  - 한 에피소드의 Agent 3명은 같은 자원을 두고 경쟁해 독립 표본이 아니다. 그래서 쌍 비교는 에피소드 값(회전이 여러 개면 그 시드의 회전 평균)을 단위로 하고, 분수로 계산해 같은 값끼리의 차이가 정확히 0이 되게 했다.
  - 실패한 에피소드는 기록하고 다음으로 넘어가며, 끝에 하나라도 실패가 있으면 종료 코드 1이다. 설정 오류(모르는 키, 정책 수, 중복 lineup, 없는 lineup을 가리키는 비교 등)는 키 경로와 함께 종료 코드 2다.
  - 기본 실험(`configs/experiments/baseline.toml`, 30개 시드 × RRR·GGG·RGG = 150 에피소드)이 이 Mac에서 4.4초(기록 포함)에 끝난다.

- F10 리플레이와 체크섬 검증(`src/mas_sandbox/telemetry/replay.py`, `replay` 명령):
  - 읽기와 검증을 나눴다. `load_run()`은 기록의 형식만 본다: 필수 파일, 표준 JSON(중복 키·`NaN` 거절), `schema_version`, 엔진 입력(격자·규칙·상태)의 키와 정수 타입, Tick 번호 연속, manifest·summary와 줄 수의 일관성, manifest 정책 배치(`lineup`)의 Agent 구성. 체크섬은 계산하지 않아서 엔진 규칙이 바뀐 뒤에도 옛 기록을 읽어 재생할 수 있다.
  - `verify_run()`은 초기 상태에서 출발해 각 줄에 기록된 "엔진에 넣은 행동"(`submitted_action`)으로 엔진을 다시 돌리고, 상태·체크섬뿐 아니라 충돌 우선순위, Agent별 적용 행동·결과·전후 값, 자원 변화, 종료 여부, 기록된 관측까지 비교한다. 끝난 실행은 `summary.json`의 Agent 점수와 지표도 다시 계산해 맞춰 본다(실험 집계가 summary를 읽으므로). events·summary의 Agent별 `policy_id`도 manifest 정책 배치(`lineup`)와 같아야 한다(정책 이름만 바꾼 기록이 다른 정책의 결과로 집계되지 않게). 첫 불일치 Tick과 다른 필드, 처음 다른 위치의 두 값을 알려 준다. 정책·모델은 부르지 않는다(정책을 만들거나 부르면 예외가 나게 바꾼 테스트로 확인).
  - 끝까지 기록되지 않은 실행(마지막 줄이 잘렸거나 manifest가 `running`)은 "중단된 실행, 마지막 정상 tick=N" 오류이고, `--allow-partial`이면 N까지 검증한다. 중간 줄 손상은 파일과 줄 번호를 담은 오류이며 `--allow-partial`로도 넘어가지 않는다.
  - `iter_frames()`는 Tick 0부터 기록된 상태 스냅샷과 그 Tick의 Agent 기록·관측을 돌려준다(F11 Viewer의 재생 데이터). 관측을 기록하지 않았으면 `observation_at()`이 직전 프레임 상태로 다시 계산한다. 기록된 관측과 다시 계산한 관측이 모든 Tick·Agent에서 같다.
  - 30개 시드 × RRR·GGG·RGG = 90 에피소드(12,096 Tick)를 기록하고 모두 검증해 불일치 0이었다(관측 없이 1.4초, 관측 포함 3.4초). 기본 실험 150 에피소드도 모두 통과한다.
- F11 관찰 Viewer(`src/mas_sandbox/viewer/`, `run --view`, `replay RUN_DIR --view`):
  - `controller.py`는 Pygame을 import하지 않는다. `LiveSource`는 Runner의 `step()`을, `ReplaySource`는 기록된 상태 스냅샷을 프레임으로 내놓고, `ViewerController`가 재생·정지·한 Tick·속도(1·2·5·10·30 Tick/초)·리셋·Agent 선택·관측 모드를 맡는다. Tick 진행은 경과 시간 누적기라 속도는 진행 빈도만 바꾼다.
  - `pygame_viewer.py`는 PLAN §12.1 배치로 그린다: 왼쪽 격자(벽, 탈출구 `E`, 보급품 `S`, 수집품 `L`, Agent 번호), 오른쪽 Tick·시드·상태·체크섬, Agent 목록, 선택 Agent의 에너지·인벤토리·마지막 행동·결과·fallback·이유, 최근 이벤트 10줄, 아래 조작 안내. 선택 Agent의 시야를 노란 마름모로 칠하고(지금 위치에서 다음 Tick에 받을 관측이라 Agent가 마름모 중심에 있다), 관측 모드(`V`)는 그 Tick에 결정하며 받은 관측으로 시야 밖 칸을 어둡게 하고 시야 밖 자원·Agent를 숨긴다.
  - 시드 42 RGG를 Viewer 컨트롤러로 끝까지 진행한 체크섬 열이 Headless `run()`과 같고, 가짜 시계로 속도를 1 → 30 → 5로 바꿔도, 20 Tick 뒤 리셋해 다시 진행해도 같다. 재생은 엔진·정책을 부르지 않고(부르면 예외가 나게 바꾼 테스트로 확인) 기록 파일의 바이트를 바꾸지 않는다.

기능별 진행 상황은 [docs/PROGRESS.md](docs/PROGRESS.md)에 기록한다.

### 설치

필요한 것: Python 3.12 이상, [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Maroco0109/multi_agent_simulator.git
cd multi_agent_simulator
uv sync
```

`uv sync`는 `.venv`를 만들고 `uv.lock`에 고정된 개발 의존성(pytest, Ruff, mypy, pygame-ce)까지 설치한다. 개발 의존성 없이 Viewer만 쓰려면 `uv sync --no-dev --extra viewer`(또는 `pip install '.[viewer]'`)다. 시뮬레이션 코어와 Headless 실행은 Pygame 없이 돈다. 특정 인터프리터를 쓰려면 경로를 지정한다.

```bash
uv sync --python /path/to/python3.12
```

### 실행

```bash
uv run python -m mas_sandbox --help
uv run python -m mas_sandbox --version
```

에피소드 하나를 실행한다(F07). `--scenario resource_race`는 현재 디렉터리의 `configs/resource_race.toml`이다. 정책은 좌석 순서대로 쉼표로 적는다.

```bash
uv run python -m mas_sandbox run --scenario resource_race --seed 1000 --policies random,greedy,greedy
```

```text
시나리오 resource_race · 시드 1000 · 정책 시드 1000
agent_id  policy  status     inventory  score
agent_01  random  EXHAUSTED          0      0
agent_02  greedy  EXHAUSTED          1      0
agent_03  greedy  EXTRACTED          6     80
종료 이유 ALL_INACTIVE · Tick 120/200
최종 체크섬 5291da419172abc8ab78c37841339086b31d814dd7053117357feded9365d4e6
기록 runs/20261216-030121_resource_race_s1000
```

실행은 기본으로 `runs/<UTC 시각>_<시나리오>_s<시드>/`에 기록된다(F08). 위치는 `--out DIR`로 바꾸고, `--no-record`면 기록하지 않는다. `--no-record-observations`는 Agent 관측을 빼서 파일을 줄인다(위 실행은 관측 포함 약 600KiB, 관측 없이 약 230KiB).

```text
runs/20261216-030121_resource_race_s1000/
  manifest.json        설정 최종값, 맵 해시, 시드, 정책 id·버전·파라미터, git commit, 실행 상태(running/completed/failed)
  initial_state.json   격자(# 벽 . 빈 칸 E 탈출구), 규칙, 공개 규칙, 초기 상태와 체크섬
  events.jsonl         Tick당 한 줄: Agent별 행동·결과·전후 상태, 자원 변화, Tick 뒤 상태와 체크섬, (선택) 관측
  summary.json         종료 이유, Tick 수, 최종 체크섬, Agent별 점수·생존 Tick (실패면 오류와 마지막 Tick)
```

`events.jsonl`의 Agent 기록 하나(Tick 1의 agent_03):

```json
{"agent_id": "agent_03", "policy_id": "greedy", "requested_action": {"type": "MOVE", "direction": "E"}, "submitted_action": {"type": "MOVE", "direction": "E"}, "fallback": null, "applied_action": {"type": "MOVE", "direction": "E"}, "outcome": "SUCCESS", "position_before": [2, 17], "position_after": [3, 17], "energy_before": 100, "energy_after": 99, "inventory_before": 0, "inventory_after": 0, "status_after": "ACTIVE", "collected": null, "reason_summary": "rule3 LOOT (3,19) d=3", "metadata": {}, "latency_ns": 43084}
```

`requested_action`은 정책이 낸 행동(정책 오류면 `null`), `submitted_action`은 엔진에 넣은 행동(정책 오류면 WAIT), `applied_action`은 실제로 적용된 행동(충돌·벽 등으로 실패하면 WAIT)이다. 같은 디렉터리가 이미 있으면 덮어쓰지 않고 종료 코드 2로 끝난다. 시각이 초 단위라 같은 명령을 1초 안에 두 번 실행해도 그렇다.

선택 옵션: `--config PATH`(설정 파일 직접 지정), `--max-ticks N`(최대 Tick 덮어쓰기), `--policy-seed N`(정책 난수 시드, 생략하면 `--seed`), `--headless`(기본값, `--view`와 함께 쓸 수 없다), `--view`(아래 "관찰 Viewer"), `--out DIR`·`--no-record`·`--no-record-observations`(기록, 위 설명). 탈출(EXTRACTED)한 Agent만 점수를 얻는다: 10 × 수집품 + 20.

종료 코드는 `0` 성공, `1` 실행 중 실패, `2` 사용법·입력·설정 오류(기록 디렉터리 충돌 포함)다.

기록은 `replay`로 검증한다(F10). 정책을 부르지 않고 기록된 행동만으로 엔진을 다시 돌려 기록과 비교한다. 실험의 에피소드 디렉터리(`runs/exp_.../episodes/<에피소드>/`)도 같은 기록이라 그대로 검증된다.

```bash
uv run python -m mas_sandbox replay runs/20261216-030121_resource_race_s1000
```

```text
기록 runs/20261216-030121_resource_race_s1000 · status completed · Tick 120
검증 통과 · 초기 상태와 Tick 120개 모두 기록과 같다
최종 체크섬 5291da419172abc8ab78c37841339086b31d814dd7053117357feded9365d4e6
```

Tick 30에서 agent_02가 낸 `MOVE N`(성공)을 `WAIT`으로 고친 기록:

```text
기록 runs/20261216-030121_resource_race_s1000 · status completed · Tick 120
검증 실패 · 첫 불일치 tick 30 · 다른 필드 state, checksum, agents · 일치한 Tick 29개
tick 30 state.agents[1][2]: 기록 0, 재실행 1
```

종료 코드는 `0` 일치, `1` 불일치, `2` 기록을 읽을 수 없음(없는 디렉터리, 손상, `schema_version` 불일치, 중단된 실행)이다. 중단된 실행은 `--allow-partial`로 마지막 정상 Tick까지 검증한다. 기록의 엔진 버전이 지금과 다르면 경고를 내고 검증을 계속한다(규칙이 바뀌었으면 실패하는 것이 정상이다).

반복 실험(F09)은 설정 파일 하나로 돌린다. `--dry-run`은 실행하지 않고 에피소드 목록만 보여 준다.

```bash
uv run python -m mas_sandbox experiment --config configs/experiments/baseline.toml --dry-run
uv run python -m mas_sandbox experiment --config configs/experiments/baseline.toml
```

```text
[  1/150] RRR-r0-s1000 완료 · Tick 100 · team_score 0 · 탈출 0
...
[150/150] RGG-r2-s1029 완료 · Tick 180 · team_score 0 · 탈출 0
실험 baseline · 에피소드 150개 · 완료 150 · 실패 0
lineup  episodes  team_score  extraction_rate  secured_loot
RRR           30        0.67            0.011          0.00
GGG           30       13.33            0.089          0.80
RGG           90        9.67            0.063          0.59
비교 GGG − RRR team_score: 차이 평균 +12.667 (n=30, 큼 8 · 같음 21 · 작음 1, 부호 검정 p=0.03906)
비교 GGG − RRR extraction_rate: 차이 평균 +0.078 (n=30, 큼 8 · 같음 21 · 작음 1, 부호 검정 p=0.03906)
기록 runs/exp_baseline_20261216-034349
```

설정 형식(`[experiment]`의 이름·시나리오·시드·좌석 회전·덮어쓰기, `[[lineups]]`, `[[comparisons]]`)은 `configs/experiments/baseline.toml`의 주석과 [F09 설계](docs/design/F09-metrics-experiment.md)에 있다. `baseline.toml`은 기능 확인용이고, Random과 Greedy의 정식 비교는 설정이 같은 `e01_baseline.toml`과 [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)에 있다.

```text
runs/exp_baseline_20261216-034349/
  experiment_manifest.json   설정, 시나리오 최종값, 코드 버전, 에피소드 목록과 상태(pending/completed/failed)
  episodes/<lineup>-r<회전>-s<시드>/   에피소드마다 F08 기록 4개(summary.json에 metrics 포함)
  agents.csv                 Agent × 에피소드 한 줄: lineup, rotation, seed, seat, agent_id, policy_id, 지표
  episodes.csv               에피소드 한 줄: 상태, 탈출률, 확정 수집품 합, team_score, 종료 이유, Tick 수
  summary_by_policy.csv      lineup × 정책 × 지표: n, mean, std, median, min, max
  paired.csv                 비교 × 지표: n, a·b 평균, 차이 평균·표준편차, b가 큰/같은/작은 시드 수, 부호 검정 p
```

```text
$ uv run python -m mas_sandbox run --scenario resource_race --seed 42 --policies greedy,greedy
mas_sandbox run: 오류: 정책 2개(greedy, greedy)가 scenario.agents(3)와 다르다
```

아래는 같은 과정을 Python에서 단계별로 보는 방법이다. 초기 월드:

```python
from pathlib import Path

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

config = load_scenario_config(Path("configs/resource_race.toml"))  # 덮어쓰기: 두 번째 인자 dict
spec, state = generate_world(config, root_seed=42)
print(spec.agent_ids, len(state.resources))
print(state_checksum(static_hash(spec), state))
```

```text
('agent_01', 'agent_02', 'agent_03') 20
6945efaca3a7d2956260252bbd24f7292da2865b24137cae9a4fc2d18f27c833
```

같은 월드에서 Agent가 받는 관측(F04):

```python
from mas_sandbox.core.observation import build_all, public_rules_from

rules = public_rules_from(spec, config.score.loot, config.score.extraction)
obs = build_all(spec, state, rules)["agent_01"]
print(obs.tick, obs.self_state.position, len(obs.visible_tiles), len(obs.visible_resources))
print([a.to_dict() for a in obs.legal_actions])
```

```text
1 Position(x=2, y=2) 23 3
[{'type': 'MOVE', 'direction': 'N'}, {'type': 'MOVE', 'direction': 'E'}, {'type': 'MOVE', 'direction': 'S'}, {'type': 'MOVE', 'direction': 'W'}, {'type': 'WAIT'}]
```

정책 없이 행동을 직접 넣어 Tick을 진행할 수 있다(F05).

```python
from mas_sandbox.core.actions import Action
from mas_sandbox.core.engine import step
from mas_sandbox.core.models import Direction

result = step(spec, state, {
    "agent_01": Action.move(Direction.E),
    "agent_02": Action.move(Direction.N),
    "agent_03": Action.collect(),
})
print(result.tick, result.priority)
for r in result.records:
    print(r.agent_id, r.outcome.name, r.position_after, r.energy_after)

while not result.terminated:  # 남은 Tick은 모두 WAIT
    result = step(spec, result.state, dict.fromkeys(result.state.active_ids(), Action.wait()))
print(result.tick, result.termination_reason, [a.status.name for a in result.state.agents])
```

```text
1 ('agent_02', 'agent_03', 'agent_01')
agent_01 SUCCESS Position(x=3, y=2) 99
agent_02 SUCCESS Position(x=17, y=1) 99
agent_03 NO_RESOURCE Position(x=2, y=17) 99
100 ALL_INACTIVE ['EXHAUSTED', 'EXHAUSTED', 'EXHAUSTED']
```

정책을 붙여 에피소드를 돌리는 반복(관측 → 정책 → 엔진)은 `EpisodeRunner`가 맡는다(F07). `step()`으로 한 Tick씩, `run()`으로 끝까지 진행한다.

```python
from mas_sandbox.runner import EpisodeRunner

runner = EpisodeRunner(config, 42, ["random", "greedy", "greedy"])
frame = runner.step()  # Tick 1
for d in frame.decisions:
    print(d.agent_id, d.policy_id, d.requested, d.reason_summary, d.fallback)
result = runner.run()  # 남은 Tick
print(result.ticks_run, result.termination_reason, result.final_checksum[:16])
print([(a.agent_id, a.status.name, a.inventory, a.score) for a in result.agents])
```

```text
agent_01 random {'type': 'MOVE', 'direction': 'W'} None None
agent_02 greedy {'type': 'MOVE', 'direction': 'E'} rule3 LOOT (18,3) d=2 None
agent_03 greedy {'type': 'MOVE', 'direction': 'W'} rule5 MOVE W (no target) None
140 ALL_INACTIVE f0a1d14e42ffcefb
[('agent_01', 'EXHAUSTED', 0, 0), ('agent_02', 'EXHAUSTED', 5, 0), ('agent_03', 'EXHAUSTED', 4, 0)]
```

시드 42에서는 Greedy 두 명이 수집품을 5개, 4개 모았지만 탈출구가 한 번도 시야(반경 3)에 들어오지 않아 소진되었다. Greedy는 기억이 없어서 지나온 탈출구도 모른다(지속 기억은 F13 Planner).

잘못된 설정은 `ConfigError`로 알려 준다. 예: `{"vision.radius": 0}`을 덮어쓰면 `vision.radius = 0: 허용 범위 1~20`.

### 관찰 Viewer

같은 설정·시드의 에피소드를 창에서 진행하거나(F11), 저장된 기록을 재생한다.

```bash
uv run python -m mas_sandbox run --scenario resource_race --seed 42 --policies random,greedy,greedy --view
uv run python -m mas_sandbox replay runs/20261216-030121_resource_race_s1000 --view
```

| 키 | 동작 |
|---|---|
| `Space` | 재생 / 정지 |
| `→` | 한 Tick 진행(재생 중이면 멈춘다) |
| `+` / `-` | 속도 1·2·5·10·30 Tick/초 (기본 5) |
| `R` | 리셋(Live는 같은 설정·시드로 처음부터, Replay는 Tick 0) |
| `1`~`9`, `Tab` | Agent 선택 / 다음 Agent |
| `V` | 전체 월드 ↔ 선택 Agent 관측 |
| `Esc` | 닫기 |

- 전체 보기의 시야 마름모는 지금 위치에서 다음 Tick에 받을 관측이라 Agent가 늘 마름모 중심에 있다. 관측 모드(`V`)는 Agent가 이 Tick에 결정하며 받은 관측(Tick 시작 상태로 만든 것)을 보여 주므로, 이동한 Agent는 Tick 시작 위치에 그려지고 패널에 관측 위치(`t20 obs at (13, 4)`)가 나온다. 소진·탈출한 Agent는 전체 보기에 시야가 없고, 관측 모드에서 마지막 관측을 보여 준다. 기록에 관측이 없으면 기록된 상태로 다시 계산한다.
- `run --view`는 실행 기록을 남기지 않는다(리셋하면 Runner를 새로 만들기 때문). 기록하면서 보려면 `--view` 없이 `run`한 뒤 `replay RUN_DIR --view`다. 창을 닫으면 에피소드가 끝났을 때 `run`과 같은 요약을 출력한다.
- `replay --view`는 검증하지 않고 기록된 상태를 그대로 재생한다(검증은 `--view` 없이 `replay`). 중단된 기록은 `--allow-partial`과 함께 쓴다.
- `viewer` 의존성(pygame-ce)이 없으면 설치 방법을 안내하고 종료 코드 2로 끝난다. 창을 정상으로 닫으면 0, Viewer 실행 중 오류(디스플레이 없음 등)는 1이다.

### 테스트와 정적 분석

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

확인한 결과(2026-12-16, macOS, Python 3.12.14, uv 0.13.15): pytest 858 passed, Ruff·mypy(strict) 오류 없음. 네트워크를 막은 샌드박스에서 API 키 없이 돌려도 858 passed다. 같은 lock을 Python 3.14.7 임시 환경에 설치하면 857 passed, 1 failed다(아주 큰 정수의 오류 문구만 다르다, [#48](https://github.com/Maroco0109/multi_agent_simulator/issues/48)). Viewer 테스트는 `SDL_VIDEODRIVER=dummy`로 창 없이 그린다. 시드 파생·난수·체크섬과 시드 42 초기 월드의 골든 값이 두 버전에서 같다는 뜻이다. 정책을 붙인 30개 에피소드의 행동·체크섬 다이제스트도 두 버전과 `PYTHONHASHSEED` 0·1·999·random에서 같았다. F00 시점에 저장소를 새 폴더에 clone해 위 설치 명령과 `uv run pytest`만으로 통과하는 것도 확인했다.

## 배운 점·한계

설계 검토에서 확인한 주요 위험: 명세의 모호한 규칙이 많으면 같은 "결정론적 엔진"도 구현마다 결과가 달라진다는 점, 문자열·Enum 해시 때문에 집합 순회 순서가 프로세스마다 바뀌는 점, 고정 맵에서는 정책이 탈출구 위치를 외울 수 있다는 점. 자세한 내용은 [docs/design/REVIEW.md](docs/design/REVIEW.md).

F01에서 배운 점: "다른 `PYTHONHASHSEED`에서 결과가 같은가"를 확인하는 테스트도 빈 통과가 될 수 있다. 처음 Agent 3명짜리 `set`은 시드 0과 12345에서 순회 순서가 우연히 같아서, 코어의 정렬을 지워도 테스트가 통과했다. 지금은 입력 순서가 실제로 달랐는지도 단언하고, 정렬을 지운 변형 코드로 테스트가 실패하는 것을 확인했다.

F02에서 배운 점: 검증과 사용이 서로 다른 파일 읽기를 거치면 "검증된 설정"이라는 말이 성립하지 않는다. 처음에는 설정 로드에서 맵을 읽어 검증한 뒤 버리고 월드 생성 때 다시 읽었는데, 그 사이에 파일이 바뀌면 다른 격자로 실험하면서 기록에는 같은 설정이 남는다. 지금은 로드할 때 한 번 읽은 맵과 그 바이트의 해시를 설정이 들고 다닌다. 또 `str.splitlines()`는 `\n` 말고도 `\f`·`\v`·`\u2028` 등에서 줄을 나눠서, 맵 파서가 허용하지 않는 문자를 조용히 받아들이고 있었다.

F03에서 배운 점: 무작위 성질 테스트는 "검사하려는 상황이 실제로 몇 번 나왔는가"를 세어 봐야 한다. 행동을 후보 7개에서 고르게 뽑았더니 무작위 상태 500개 중 충돌 패배가 6건뿐이어서, 충돌 규칙을 검사한다는 테스트가 사실상 몇 사례에 기대고 있었다. 이동 비율을 높이고 모든 결과 종류가 나왔는지를 테스트 안에서 단언하게 했다. 또 성질 테스트의 기대값을 구현이 쓰는 판정 함수로 계산하면 "그 함수를 연결했는가"만 확인하게 되므로, 상태에서 직접 계산한 독립 기준과 비교한다.

F04에서 배운 점: "숨은 정보가 없다"를 테스트로 보이려면 출력 키 목록만으로는 부족하다. 키를 평평한 집합으로 비교하면 다른 Agent 항목에 `energy`가 끼어도 자기 상태의 `energy` 때문에 통과한다. 그래서 키를 경로째(`visible_agents[].agent_id`) 고정하고, 정책이 속성으로 읽을 수 있는 dataclass 필드 이름도 고정하고, 관측에서 닿는 모든 객체가 불변이며 월드 객체를 참조하지 않는지 따라가며 확인한다. 또 처음에는 `legal_actions`를 생성자 인자로 받아서, 손으로 만든 관측은 벽 쪽 이동을 legal로 적어도 만들어졌다. 지금은 관측이 생성될 때 자기 정보로 직접 계산하는 파생 필드라 그런 관측을 만들 수 없다.

F05에서 배운 점: 결정론 테스트는 "순서가 결과를 바꿀 수 있는 상황"이 실제로 나와야 의미가 있다. 행동 맵 삽입 순서를 뒤집어 비교하는 테스트를 처음에는 초안 맵에서만 돌렸는데, 시작점이 서로 멀어 같은 칸 경쟁이 거의 없었다. 그래서 엔진이 충돌 승자를 "먼저 들어온 Agent"로 정하게 일부러 망가뜨려도 통과했다. Agent 5명을 5×5 맵에 몰아넣은 사례를 더해 충돌이 20번 이상 나오는지까지 단언하자 같은 변형이 실패했다. 엔진 코드를 일부러 틀리게 바꾼 변형 24가지(탈출 Tick 에너지 소모, 상한을 소모 뒤에 적용, 소진·시간 초과 순서 뒤집기, 종료 이유 순서, 우선순위를 직전 Tick으로 등)는 모두 하나 이상의 테스트가 잡았다. 또 정적 해시를 spec "값"으로 캐시했더니, `True == 1`처럼 Python에서는 같다고 판정되지만 정규화 JSON은 다른 spec이 앞서 계산된 해시를 받을 수 있었다(독립 리뷰가 재현). 체크섬이 그 프로세스에서 먼저 무엇을 계산했는지에 따라 달라지는 셈이라, 같은 객체일 때만 다시 쓰는 캐시로 바꿨다.

F06에서 배운 점: 정책 격리를 "정책이 무엇을 import하는가"로만 검사하면 간접 경로를 놓친다. 허용된 모듈이 금지된 모듈을 import하면 직접 import 검사는 통과한다. 그래서 새 프로세스에서 정책 패키지만 import한 뒤 실제로 올라온 모듈 목록에 엔진·리졸버·시나리오가 없는지도 본다. 또 "같은 거리면 `(y, x)`가 작은 목표" 규칙은 BFS 발견 순서와 대부분 일치해서, 둘이 갈리는 입력(발견은 `(3,1)`이 먼저인데 `(y, x)`는 `(1,1)`이 작은 경우)을 일부러 골라야 테스트가 규칙을 실제로 검사한다. 정책 코드를 31가지로 일부러 틀리게 바꿔 보고 모두 테스트가 실패하는 것을 확인했다.

F07에서 배운 점: 정책 예외를 WAIT으로 바꾸는 fallback은 에피소드를 지키지만, 같은 장치가 테스트의 실패도 삼킨다. 가짜 정책의 `decide()` 안에 쓴 `assert`가 던진 `AssertionError`도 `Exception`이라 Runner가 POLICY_ERROR로 처리했고, "같은 Tick의 모든 관측은 같은 스냅샷" 테스트가 Agent 하나의 관측을 이전 Tick으로 바꾼 변형 코드로도 통과했다(독립 리뷰가 재현). 지금은 어긋남을 목록에 모아 실행이 끝난 뒤 단언하고, fallback이 하나도 없었는지도 함께 본다. 또 `PolicyDecision`이 만들 때 metadata를 검사해도 dict 자체는 가변이라 정책이 그 뒤에 float를 넣을 수 있었다. "생성 시 검사"는 불변 객체에서만 경계가 된다. 그래서 Runner가 기록할 때 다시 검사한다. 변형 테스트를 돌리다 `.pyc` 캐시가 크기가 같은 변형(`return 1`↔`return 2`)을 같은 초 안에 되돌린 원본으로 착각해, 원래 코드에서 테스트가 실패하는 일도 겪었다. 변형 테스트는 바이트코드를 쓰지 않고 돌린다. Runner·CLI 코드를 42가지로 일부러 틀리게 바꿔 보고 모두 테스트가 실패하는 것을 확인했다.

F08에서 배운 점: "기록만으로 엔진을 다시 돌려 체크섬이 같다"는 테스트도 기록의 모든 필드를 검사하지는 않는다. 기록기가 `submitted_action`(낸 행동) 자리에 `applied_action`(적용된 행동)을 쓰게 바꿔도 그 테스트는 통과했다. 실패한 행동은 WAIT으로 적용되므로, 적용된 행동으로 다시 돌려도 결과 상태가 같기 때문이다. 리플레이 검증(F10)이 충돌 해소까지 확인하려면 낸 행동이 남아야 하므로, 일부러 맵 밖으로 나가려는 정책으로 두 필드가 갈리는 사례를 만들어 따로 검사한다. 또 실행 시작 실패(기록 디렉터리 충돌)와 실행 중 실패를 CLI가 다른 종료 코드로 알리려면 Runner가 둘을 나눠 부를 수 있어야 했다. 그래서 리스너 시작만 하는 `start()`를 더했다. 기록·CLI·Runner 코드를 37가지로 일부러 틀리게 바꿔 보았고, 36가지에서 테스트가 실패했다. 남은 하나는 동작이 같은 변형이다. 독립 리뷰가 찾은 두 문제도 고쳤다. 하나는 `start()`로 시작하면 리스너 안의 재진입이 막히지 않던 것이다. 다른 하나는 쓰기와 flush 사이에 Ctrl-C가 오거나 디스크가 차면 실패 기록의 events 줄 수가 `last_tick`과 어긋나던 것이다. 지금은 Tick마다 flush를 마친 위치를 기억해 두었다가 실패하면 그 위치까지로 자른다.

F09에서 배운 점: 집계 테스트는 입력 값이 모두 같으면 아무것도 검사하지 않는다. 설계의 소규모 실험(최대 30 Tick)은 모든 에피소드의 점수가 0이라, 쌍 비교의 방향을 `a − b`로 뒤집거나, 회전 평균 대신 첫 회전만 쓰거나, 표준편차를 모집단 식으로 바꿔도 588개 테스트가 모두 통과했다(독립 리뷰가 변형으로 재현). 지금은 점수를 손으로 정한 가짜 에피소드 결과로 평균·표준편차·승/무/패를 손계산 값과 비교하고, 실제 실행도 탈출자가 나오는 200 Tick 설정에서 `paired.csv`를 `episodes.csv`로 따로 계산해 맞춘다. 또 동률 판정을 float으로 하면 1/3 + 2/3과 1/3 × 3 같은 회전 평균이 끝자리에서 갈릴 수 있어 쌍 비교는 분수로 계산한다. 리뷰가 찾은 다른 두 문제도 고쳤다. 하나는 macOS 파일 시스템이 대소문자를 가리지 않아 lineup `RRR`과 `rrr`의 에피소드 디렉터리가 겹치던 것이다(지금은 설정 오류). 다른 하나는 지표 계산이 실패하면 기록이 `running`으로 남던 것이다(지금은 기록기가 실패 기록을 쓴다).

F10에서 배운 점: "체크섬이 같다"는 검증은 상태만 지킨다. 실패한 행동(맵 밖 이동)의 제출 행동을 WAIT으로 바꾸면 적용 결과가 같아 모든 상태와 체크섬이 그대로라, 상태만 비교하는 리플레이는 판정 기록이 바뀐 것을 놓친다. 그래서 엔진이 정하는 필드를 모두 비교하고, 같은 이유로 독립 리뷰가 지적한 기록된 관측과 summary의 점수·지표도 다시 계산해 맞춘다("검증 통과"가 화면과 실험 집계까지 보증해야 한다). 또 읽기와 검증을 나눴다. 읽기는 형식만 보고 체크섬을 계산하지 않아서, 엔진 규칙을 바꾸면 옛 기록의 검증은 실패하지만 재생은 계속 된다. 손상 감지는 파이썬 기본값을 믿을 수 없었다. `json`은 `NaN`과 중복 키를 받고, `0 == 0.0 == False`이며, `Path.exists()`는 권한 오류를 그대로 내고, FIFO를 열면 멈춘다. 각각 거절하거나 오류로 바꾸고 테스트로 고정했다. 리플레이·CLI 코드를 59가지로 일부러 틀리게 바꿔 모두 테스트가 실패하는 것을 확인했다. 처음 살아남은 변형 하나는 "기록에만 있는 키" 테스트가 우연히 MOVE를 골라 값 차이로 통과하던 경우였다.

F11에서 배운 점: 화면 코드도 "그리지 않음"과 "그렸다가 덮음"을 구분해 시험해야 한다. 관측 모드에서 시야 밖 자원이 원래 색으로 보이지 않는지만 확인했더니, 렌더러가 모든 자원을 그린 뒤 어둡게 덮도록 일부러 바꿔도 통과했다. 지금은 시야 밖 자원 칸이 아무것도 없는 어두운 빈 칸과 같은 픽셀인지 본다. 또 시간 누적기 테스트는 경계 바깥 값만 쓰면 상한이 1배인지 10배인지 구분하지 못했고, 부동소수점 때문에 `1000.4 - 1000.0`이 0.4보다 작아 Tick 하나가 덜 나왔다(가짜 시계에는 이진수로 정확한 시간을 쓴다). 창을 열면 안 되는 테스트에서 회귀가 나면 실제 이벤트 루프에 들어가 멈추므로, 루프를 예외로 바꿔 끼워 멈추지 않고 실패하게 했다. Viewer·CLI 코드를 53가지로 일부러 틀리게 바꿔 모두 테스트가 실패하는 것을 확인했다(처음 41가지 중 7가지가 살아남아 테스트를 더했다). 독립 리뷰는 기록된 관측의 좌표를 검사하지 않아 큰 정수가 Pygame까지 가 `replay --view`가 죽는 경로를 찾았다. 읽기(F10)가 형식만 보는 만큼, 기록 값을 화면에 쓰는 쪽이 범위를 다시 확인한다. PR 리뷰에서는 "Viewer가 시야를 다시 계산하지 않는다"는 원칙 때문에 Tick k에 결정한 관측으로 전체 보기의 마름모를 칠해, 이동한 Agent와 마름모가 한 칸 어긋난다는 지적을 받았다(시드 42 재생의 ACTIVE Agent-프레임 360개 중 314개). 재생에서는 다음 Tick의 관측을 다음 프레임이 이미 들고 있어서, 계산을 늘리지 않고 그 값을 앞 프레임의 시야로 쓰면 됐다(Live는 Tick마다 관측을 한 번 더 만든다, 140 Tick에 약 8ms). 원칙을 지키는 방법이 하나뿐이라고 생각해 화면이 틀린 것을 "한계"로 적어 두었던 것이 실수였다.

F12에서 배운 점: 유의한 차이와 잘하는 정책은 다르다. Greedy가 Random보다 높았지만(p = 0.039) 91%가 탈출하지 못했고, 시드 30개 중 21개는 둘 다 0점이라 검정은 나머지 9개에만 기댄다. 기록을 세어 보니 다음 개선의 범위도 보였다. 설계에서 후보로 둔 "탈출구 위치 기억"이 직접 도울 수 있는 Agent는 `GGG` 90명 중 6명까지이고, 76명은 탈출구를 본 적이 없어 탐색 방식이 바뀌어야 한다. 손으로 옮긴 수치는 틀리기 쉬워서, 실험을 다시 돌려 문서의 표와 주요 수치를 대조하는 테스트를 두었다.

한계: 기록은 flush만 하고 fsync는 하지 않아 전원 차단까지 막지는 않는다. 관측까지 기록하면 140 Tick 에피소드 하나가 약 690KiB라, 반복 실험은 관측을 끄고 기록한다(150 에피소드 39MiB). 실험은 순차 실행이고 중간에 멈추면 처음부터 다시 돌린다(150 에피소드 4초라 이어서 돌리는 기능은 아직 없다). 쌍 비교 검정은 표준 라이브러리만으로 되는 정확 부호 검정뿐이다. 리플레이 검증은 기록이 엔진 결과와 맞는지만 본다. 엔진으로 처음부터 다시 만든 기록(일관된 위조)은 막지 못하고, manifest의 시드·시나리오 설정과 초기 상태의 연결도 보지 않는다. 정책 배치는 manifest·events·summary가 서로 맞는지만 본다(세 파일을 모두 같게 바꾼 기록은 막지 못한다). 엔진 규칙이나 지표 정의를 바꾸면 옛 기록의 검증은 실패한다(재생은 스냅샷으로 계속 된다). 이전 `schema_version` 기록을 바꾸는 변환기는 스키마가 처음 바뀔 때 만든다. Viewer 화면 글자는 ASCII만 나오고(기본 글꼴에 한글이 없다), `run --view`는 기록을 남기지 않으며, Replay에서 뒤로 가기는 없다. 무인 작업이라 실제 창은 스크립트로 넣은 키 이벤트로만 확인했다.

## 관련 기술

Python 3.12, 멀티 에이전트 시뮬레이션, 결정론적 시뮬레이션·재현성, BFS 경로 탐색·규칙 기반 Agent, Protocol 기반 플러그인 인터페이스, 옵저버(리스너) 패턴·장애 격리(fallback), argparse CLI 설계, 이산 시간(Tick) 상태 전이·동시 행동 해소, 부분 관측(POMDP), 이벤트 소싱·리플레이 검증(체크섬), 손상 감지 파서(엄격한 JSON·스키마 버전), JSONL 이벤트 로그·원자적 파일 교체(`os.replace`)·실행 메타데이터(manifest), 실험 설계(시드·좌석 회전, 쌍 비교), 비모수 통계 검정(정확 부호 검정)·`fractions` 정확 산술, CSV 집계, 변형 테스트(mutation testing), pytest·mypy·Ruff, uv, Pygame(pygame-ce) 렌더링·이벤트 루프, MVC 분리(화면 없는 컨트롤러 테스트)·주입 가능한 시계, headless 렌더 테스트(SDL dummy 드라이버), optional 의존성, LLM Agent·강화학습(예정)
