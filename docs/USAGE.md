# 시뮬레이터 실행 옵션과 Python 예제

[README의 설치 절차](../README.md)를 마친 뒤 저장소 루트에서 실행한다. 아래 실행 기록과 디렉터리 이름은 예시다. 재생할 때는 자신의 실행 결과에 표시된 경로를 사용한다.

## 에피소드 실행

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

## 기록 검증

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

설정 형식(`[experiment]`의 이름·시나리오·시드·좌석 회전·덮어쓰기, `[[lineups]]`, `[[comparisons]]`)은 `configs/experiments/baseline.toml`의 주석과 [F09 설계](design/F09-metrics-experiment.md)에 있다. `baseline.toml`은 기능 확인용이고, Random과 Greedy의 정식 비교는 설정이 같은 `e01_baseline.toml`과 [docs/EXPERIMENTS.md](EXPERIMENTS.md)에 있다.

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

## Python에서 단계별 실행

초기 월드를 생성한다.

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

## Pygame 조작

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
