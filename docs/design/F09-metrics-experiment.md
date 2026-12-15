# F09 — 지표와 반복 실험

Phase 2 · 의존: F08 · PLAN §3.2, §9.1, §9.2

## 목적

기록된 이벤트에서 PLAN §9.1 지표를 계산하고, 시드 목록 × lineup × 좌석 회전을 한 번에 돌려 CSV로 집계하는 `experiment` 명령을 만든다.

## 범위

포함
- `telemetry/metrics.py`: 이벤트 dict 목록 → Agent·에피소드 지표(실행 중 프레임과 저장된 파일 모두에 같은 함수 사용)
- `summary.json`에 `metrics` 블록 추가
- `runner/experiment.py`, `cli.py`의 `experiment` 하위 명령, `configs/experiments/baseline.toml`
- 좌석 회전(DD-29), 쌍 비교(paired difference)

범위 밖
- 병렬 실행 → PLAN §2 확장 방향, 측정 후 필요할 때
- pandas·matplotlib 분석 → PLAN §10 "이후"
- LLM 비용 지표(API Usage, Score per Cost) → F15, Team Success → F14

## 구현 단계

1. Agent 지표 함수(아래 표). → 완료: T-F09-01 통과.
2. F08 `summary.json`에 `metrics`(Agent별 + 에피소드 집계)를 넣는다. → 완료: 기존 F08 테스트와 T-F09-01 통과.
3. 실험 설정 로더(DD-19 방식) → 완료: T-F09-02 통과.
4. 좌석 회전과 에피소드 목록 생성. → 완료: T-F09-03 통과.
5. 실행기: `experiment --config PATH [--dry-run]`. `--dry-run`은 실행하지 않고 에피소드 목록과 개수만 출력한다. 실제 실행은 에피소드를 순서대로 돌려 F08 기록을 `episodes/` 아래 남긴다. 실패한 에피소드는 기록하고 다음으로 넘어가며, 끝에 실패가 하나라도 있으면 종료 코드 1. → 완료: T-F09-04, T-F09-06 통과.
6. 집계: `agents.csv`, `summary_by_policy.csv`, 설정에 적힌 비교의 `paired.csv`. → 완료: T-F09-05, T-F09-07 통과.

## 지표 정의

| 지표 | Agent 단위 정의 | 비고 |
|---|---|---|
| `final_status` | 최종 status | F12 종료 상태 분포(EXTRACTED/EXHAUSTED/TIMED_OUT) |
| `extracted` | 최종 status가 EXTRACTED | Extraction Rate = 정책의 Agent 중 extracted 비율 |
| `secured_loot` | extracted면 최종 inventory, 아니면 0 | |
| `raw_loot`, `supplies` | `collected`가 LOOT·SUPPLY인 Tick 수 | 실패 원인 분석용 |
| `score` | F02 `score()` | |
| `survival_ticks` | DD-02 | resource_race에서는 일찍 탈출할수록 작아진다. 성과 순위에 쓰지 않고 소진 시점 분석에만 쓴다 |
| `decisions` | ACTIVE로 결정한 Tick 수 | `survival_ticks`와 같다 |
| `invalid_rate` | (Invalid Outcome 수 + `BAD_RETURN` 수) / decisions | DD-06 |
| `conflict_rate` | `COLLISION_LOST` 수 / 제출된 MOVE 수 (MOVE가 0이면 빈 값) | |
| `fallback_rate` | fallback 수 / decisions | `BAD_RETURN`은 invalid와 fallback에 모두 센다 |
| `latency_mean_ns`, `latency_p50_ns`, `latency_p95_ns` | 판단 시간의 평균과 nearest-rank 백분위 | 비결정 값. 결정론 비교에서 뺀다 |
| `revisit_rate` | (방문 수 − 고유 칸 수) / 방문 수, 방문 = 시작 칸 + 매 Tick `position_after` | E03 대비 |

에피소드 집계: `extraction_rate`, `total_secured_loot`, `team_score`(점수 합), `termination_reason`, `ticks_run`.

## 실험 설정 예 (`configs/experiments/baseline.toml`)

```toml
[experiment]
name = "baseline"
scenario = "resource_race"
seeds = { start = 1000, count = 30 }
rotate_seats = true
record_observations = false

[experiment.overrides]           # 선택. F02 설정 키를 점 경로로 덮어쓴다
# "scenario.max_ticks" = 30

[[lineups]]
id = "RRR"
policies = ["random", "random", "random"]

[[lineups]]
id = "GGG"
policies = ["greedy", "greedy", "greedy"]

[[lineups]]
id = "RGG"
policies = ["random", "greedy", "greedy"]

[[comparisons]]
a = "RRR"
b = "GGG"
metrics = ["team_score", "extraction_rate"]
```

`scenario`는 F07 `--scenario`와 같은 ID(`configs/<ID>.toml`)이고, `[experiment.overrides]`는 그대로 F02 `load_scenario_config(path, overrides)`에 넘긴다. 키 검증도 F02가 한다.

출력: `runs/exp_<name>_<UTC 시각>/`(DD-22) 아래 `experiment_manifest.json`(설정, 에피소드 목록과 상태, 코드 버전), `episodes/<lineup>-r<rotation>-s<seed>/`(F08 형식), `agents.csv`(Agent×에피소드 한 줄: experiment, lineup, rotation, seed, seat, agent_id, policy_id, 지표들), `summary_by_policy.csv`(lineup×policy별 n, 평균, 표준편차, 중앙값, 최솟값, 최댓값), `paired.csv`.

쌍 비교: 같은 시드의 에피소드끼리 짝짓는다. 한 에피소드의 Agent 3명은 같은 자원을 두고 경쟁하므로 독립 표본이 아니다. 그래서 분석 단위는 에피소드 수준 값(회전이 여러 개면 그 시드의 회전 평균)이다. `paired.csv`에는 지표별 n, 차이(= b − a)의 평균·표준편차, b가 큰/같은/작은 시드 수, 정확 부호 검정(이항, `math.comb`) 양측 p값을 쓴다.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F09-01 | 지표 계산 | 손으로 만든 이벤트 10 Tick(MOVE 6회: 그중 BLOCKED_WALL 2, COLLISION_LOST 1 / LOOT COLLECT 2 / BAD_RETURN 1 / 마지막 EXTRACT 1) → invalid 0.3, fallback 0.1, conflict 1/6, secured_loot 2, score 40 |
| T-F09-02 | 설정 검증 | 모르는 키, 정책 수 ≠ agents, 중복 lineup id, 없는 lineup을 가리키는 비교 → 각각 오류(종료 코드 2) |
| T-F09-03 | 좌석 회전 | `RGG` → `[R,G,G]`, `[G,G,R]`, `[G,R,G]`. `GGG` → 1개. `rotate_seats=false` → 원래 배치 1개 |
| T-F09-04 | 소규모 실험 | 시드 2개 × (`RRR`, `RGG`), `[experiment.overrides]`로 `"scenario.max_ticks" = 30` → 에피소드 2 + 6 = 8개, `agents.csv` 24줄, 모든 에피소드 디렉터리에 F08 파일 4개 |
| T-F09-05 | 집계 결정론 | 같은 실험을 두 번 → `agents.csv`·`summary_by_policy.csv`가 latency 열을 빼면 같음 |
| T-F09-06 | 실패 격리 | 특정 시드의 에피소드에서만 `engine.step`이 예외를 내도록 바꿈(T-F08-02 방식. `decide()` 예외는 Runner가 fallback으로 흡수하므로 실패를 만들지 못한다) → 그 에피소드만 `failed`, 나머지 완료, 종료 코드 1 |
| T-F09-07 | 쌍 비교 수식 | 고정 숫자 쌍 5개(차이 +2, +1, 0, −1, +3)로 평균 1.0, 승/무/패 3/1/1, 부호 검정 p = 0.625(무승부 제외 n=4, 3승) |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 2의 "`resource_race` 시나리오 점수 계산"(F02와 함께), "기본 반복 실험 및 CSV 집계", §14.2 "탈출 성공자만 점수 확정"(F02와 함께)을 체크한다.

## 인터페이스 (초안)

```python
def agent_metrics(events: Sequence[Mapping[str, object]], agent_id: str,
                  final: Mapping[str, object], weights: ScoreWeights) -> dict[str, float | int | None]: ...
def episode_metrics(events: Sequence[Mapping[str, object]], summary: Mapping[str, object]) -> dict[str, object]: ...

@dataclass(frozen=True)
class ExperimentConfig:
    name: str; scenario: str; seeds: tuple[int, ...]; rotate_seats: bool
    record_observations: bool; lineups: tuple[Lineup, ...]; comparisons: tuple[Comparison, ...]

def seat_rotations(policies: Sequence[str], rotate: bool) -> list[tuple[str, ...]]: ...
def run_experiment(config: ExperimentConfig, out_root: Path) -> ExperimentResult: ...
```

## 위험·미결정

- 30시드 × (1 + 1 + 3) = 150 에피소드는 순차 실행으로 충분할 것으로 예상한다(F07 실측 × 150). 실측이 수 분을 넘으면 병렬화를 별도 기능으로 제안한다.
- 표준 라이브러리에는 Wilcoxon 부호순위 검정이 없어 부호 검정만 넣는다. 더 강한 검정이 필요해지면 scipy 도입을 별도 결정으로 다룬다.
