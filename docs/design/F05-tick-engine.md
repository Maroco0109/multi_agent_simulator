# F05 — Tick 엔진과 종료 규칙

Phase 1 · 의존: F03 (실제 맵 통합 테스트에는 F02가 있으면 쓰고, 없으면 테스트용 상태로 대신한다) · PLAN §5.4, §5.5

## 목적

`step(spec, state, actions)` 하나로 Tick 하나를 처리해 새 상태, Agent별 기록, 체크섬, 종료 여부를 돌려준다. 정책·UI·파일 없이 미리 정한 행동만으로 에피소드를 끝까지 진행할 수 있게 하는 것이 Phase 1의 완료 조건이다.

## 범위

포함
- `core/engine.py`: `collision_priority()`, `step()`, `AgentTickRecord`, `ResourceChange`, `TickResult`
- 상태 전이 순서(DD-03), 비활성 처리(DD-04), 입력 계약(DD-08), 종료 판정

범위 밖
- 관측 생성과 정책 호출 → F07(엔진은 행동만 받는다)
- 시나리오별 성공 판정 → MVP는 F02 `score()`, 일반화는 F14

## 구현 단계

1. 입력 계약 검사(DD-08). → 완료: T-F05-07 통과.
2. `collision_priority(spec, tick)`(DD-07). → 완료: T-F05-09 통과.
3. `resolve()`(F03) 호출 후 Agent별로 DD-03의 1~4단계를 적용하고 `AgentTickRecord`·`ResourceChange`를 만든다. 자원 스택 감소와 제거는 여기서 한다(DD-15). → 완료: T-F05-01~T-F05-06 통과.
4. 종료 판정은 이 순서로 한다: `t == max_ticks`이면 `MAX_TICKS`(DD-03 4단계로 남은 ACTIVE는 이미 TIMED_OUT이고, 마지막 Tick에 전원이 탈출·소진해도 `MAX_TICKS`), 아니고 ACTIVE가 없으면 `ALL_INACTIVE`. → 완료: T-F05-08 통과.
5. 체크섬: `state_checksum(static_hash(spec), new_state)`를 `TickResult`에 넣는다. `static_hash`는 에피소드마다 한 번 계산해 캐시한다. → 완료: T-F05-10, T-F05-11 통과.
6. 불변식·스크립트 에피소드 테스트. → 완료: T-F05-12, T-F05-13 통과.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F05-01 | 기본 소모 | WAIT: 100 → 99. 벽으로 MOVE(`BLOCKED_WALL`): 50 → 49, 위치 그대로 |
| T-F05-02 | SUPPLY 수집 | 50 → 69. 90 → 99. 1 → 20(ACTIVE 유지). 스택 1이면 자원 제거, 스택 2면 1로 감소, `ResourceChange` 기록 |
| T-F05-03 | 탈출 | 에너지 1, 탈출구 위 EXTRACT → EXTRACTED, 에너지 1, 인벤토리 유지 |
| T-F05-04 | 소진 | 에너지 1에서 WAIT → EXHAUSTED, 에너지 0 |
| T-F05-05 | 마지막 Tick 우선순위 | `t = max_ticks`에서 에너지 5 WAIT → TIMED_OUT. 에너지 1 WAIT → EXHAUSTED. 탈출구 위 EXTRACT → EXTRACTED |
| T-F05-06 | 점유 해제 시점 | A가 Tick t에 EXTRACT하는 칸으로 B가 같은 Tick에 MOVE → B `BLOCKED_OCCUPIED`. Tick t+1에 같은 MOVE → 성공 |
| T-F05-07 | 입력 계약 | ACTIVE Agent 행동 누락 → `ValueError`. 비활성 Agent 행동 포함 → `ValueError` |
| T-F05-08 | 종료 | `t < max_ticks`에서 모두 비활성 → `terminated=True, reason="ALL_INACTIVE"`. `max_ticks=3`에서 3번째 Tick 후 → `"MAX_TICKS"`, ACTIVE였던 Agent는 모두 TIMED_OUT |
| T-F05-09 | 우선순위 | 같은 `(collision_seed, t)` → 같은 순서. Tick 1~300에서 각 Agent가 1순위인 Tick이 각각 1번 이상 |
| T-F05-10 | 입력 순서 무관 | 행동 맵 삽입 순서를 뒤집어도 `TickResult`(체크섬 포함) 동일 |
| T-F05-11 | 프로세스 간 결정론 | 같은 스크립트 에피소드를 `PYTHONHASHSEED=0`과 `=999` 하위 프로세스로 실행 → Tick별 체크섬 열 동일 |
| T-F05-12 | 불변식 | 시드 50개 × 각 Tick마다 `DeterministicRng`로 후보 7개 중 하나씩 고른 에피소드에서 매 Tick: ACTIVE Agent들이 서로 다른 통과 가능 칸에 있음, 0 ≤ energy ≤ max_energy, 남아 있는 자원 수량 ≥ 1, tick이 1씩 증가, `max_ticks` 이내 종료 |
| T-F05-13 | 스크립트 에피소드 | 테스트용 맵에서 미리 정한 행동 목록으로 LOOT 2개를 모아 탈출하는 Agent와 끝까지 WAIT하는 Agent → 최종 상태가 각각 EXTRACTED(인벤토리 2) / EXHAUSTED 또는 TIMED_OUT(초기 에너지와 max_ticks로 계산한 값) |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN Phase 1 완료 기준(미리 정한 행동 집합으로 에피소드 완주, GUI·네트워크·외부 모델 없이 동작)을 T-F05-13과 F01의 T-F01-07로 확인한다. 체크할 PLAN 항목: §13 Phase 1의 "`WorldState`, `AgentState`, `Resource`, `Action`, `Observation` 모델"과 "관측 생성, 행동 검증, 동시 이동 충돌 처리"(둘 다 F01·F03·F04가 머지된 경우), "자원 수집, 에너지 소모, 탈출 및 종료 조건", "핵심 불변식과 시드 재현성 테스트". §14.1 "자원 스택…", "마지막 에너지…", "소진·탈출·시간 초과…", "시드·입력 순서 결정론", §14.2 "활성 Agent는 서로 다른…", "에너지 0~100…", "최대 Tick에서 TIMED_OUT".

## 인터페이스 (초안)

```python
@dataclass(frozen=True)
class AgentTickRecord:
    agent_id: str
    submitted: Action
    applied: Action
    outcome: Outcome
    position_before: Position; position_after: Position
    energy_before: int; energy_after: int
    inventory_before: int; inventory_after: int
    status_after: AgentStatus
    collected: ResourceType | None

@dataclass(frozen=True)
class ResourceChange:
    position: Position; type: ResourceType; amount_before: int; amount_after: int

TerminationReason = Literal["ALL_INACTIVE", "MAX_TICKS"]

@dataclass(frozen=True)
class TickResult:
    tick: int
    priority: tuple[str, ...]
    records: tuple[AgentTickRecord, ...]        # 이 Tick에 ACTIVE였던 Agent, id 순
    resource_changes: tuple[ResourceChange, ...]  # (y, x) 순. amount_after == 0이면 상태에서 지워짐
    state: WorldState
    checksum: str
    terminated: bool
    termination_reason: TerminationReason | None

def collision_priority(spec: WorldSpec, tick: int) -> tuple[str, ...]: ...
def step(spec: WorldSpec, state: WorldState, actions: Mapping[str, Action]) -> TickResult: ...
# 구현 메모(F05): DD-08 위반 말고도 이미 끝난 상태(tick == max_ticks 또는 ACTIVE 없음),
# spec.agent_ids와 Agent 구성이 다른 상태, ACTIVE Agent가 벽·맵 밖에 있거나 겹친 상태는 ValueError.
# 값이 Action이 아니면 TypeError. F10 verify_run이 손상된 기록에서 만든 상태도 여기서 멈춘다.
```

## 위험·미결정

- 매 Tick 새 `WorldState`를 만드는 비용은 Agent 3·자원 20 규모에서 무시할 수준으로 예상한다. 실제 측정은 F07 성능 확인에서 하고, Agent 수를 늘리는 Phase에서 PLAN §14.3대로 다시 잰다. F05 구현 시점 측정(초안 맵 시드 42, Agent 3·자원 20, Python 3.12.14, Apple Silicon): `step()` 한 번 약 37µs(체크섬 포함, `static_hash`는 spec 객체당 한 번 계산).
