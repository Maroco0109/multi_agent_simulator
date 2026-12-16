# F06 — 정책 인터페이스, Random·Greedy, BFS

Phase 2 · 의존: F04 · PLAN §7.1~7.3

## 목적

관측만 받아 행동을 고르는 공통 정책 인터페이스와 두 기준선 정책(Random, Greedy), 그리고 Greedy가 쓰는 BFS를 만든다.

## 범위

포함
- `policies/base.py`: `PolicyDecision`, `AgentPolicy` Protocol
- `policies/random_policy.py`, `policies/greedy.py`, `policies/pathfinding.py`
- `policies/__init__.py`: 등록표 `make_policy(policy_id, params)`
- 정책 격리 테스트(DD-30)

범위 밖
- 지속 기억, 탐색 전략 → F13(Planner). Greedy는 PLAN §7.3대로 현재 관측만 쓴다.
- Utility 정책 → F13, LLM → F15, RL → F16
- 정책 예외 처리 → F07(Runner의 일)

모듈 이름은 PLAN §11대로 `random_policy.py`다. `random.py`로 두면 표준 라이브러리 `random`과 이름이 같아 읽는 사람과 도구가 헷갈린다.

## 구현 단계

1. `PolicyDecision`, `AgentPolicy`(아래 인터페이스). 정책은 `policy_id`와 `version` 문자열을 가진다(manifest 기록용). → 완료: mypy가 두 정책을 `AgentPolicy`로 받아들인다.
2. `bfs_path(passable, start, goals)`: 4방향, DD-01 순서로 확장, 먼저 발견한 부모 유지, 같은 거리 목표는 `(y, x)`가 작은 것(DD-25). → 완료: T-F06-01 통과.
3. `RandomPolicy`: `reset`에서 `DeterministicRng(seed)`를 만들고 `decide`는 `rng.choice(observation.legal_actions)`. → 완료: T-F06-02 통과.
4. `GreedyPolicy`: 아래 판단 순서. 임계값은 생성자 파라미터 `low_energy=30, return_loot=3, critical_energy=20`. `reason_summary`에 선택한 규칙과 목표를 짧게 남긴다(예: `"rule3 LOOT (7,5) d=2"`). → 완료: T-F06-03 통과.
5. 등록표: `make_policy("random")`, `make_policy("greedy", {"low_energy": 25})`. 알 수 없는 id나 파라미터는 사용 가능한 목록을 담은 오류. → 완료: T-F06-04 통과.
6. 격리 테스트(DD-30). → 완료: T-F06-05, T-F06-06 통과.

### Greedy 판단 순서 (PLAN §7.3 + DD-25)

"알려진 통과 가능 칸"에서 자기 위치를 시작으로 BFS 거리를 한 번 계산하고, 도달 가능한 목표만 후보로 둔다.

1. `energy <= low_energy`이고 도달 가능한 SUPPLY가 있으면 가장 가까운 SUPPLY. 단 에너지가 `max_energy`면 건너뛴다(SUPPLY_FULL, DD-05. `low_energy`를 `max_energy` 이상으로 준 설정에서만 의미가 있다).
2. 1이 아니고 (`inventory >= return_loot` 또는 `energy <= critical_energy`)이며 도달 가능한 EXIT가 있으면 가장 가까운 EXIT.
3. 그 외 도달 가능한 LOOT가 있으면 가장 가까운 LOOT.
4. 목표가 현재 칸이면 SUPPLY·LOOT는 `COLLECT`, EXIT는 `EXTRACT`. 아니면 BFS 경로의 첫 칸 방향으로 `MOVE`.
5. 목표가 없으면 legal_actions의 MOVE 중 `rng.choice`, MOVE가 하나도 없으면 `WAIT`.

다른 Agent가 서 있는 칸을 통과 불가로 보므로, 두 Greedy가 서로의 칸을 지나야 하는 경로만 있을 때도 같은 실패 이동을 반복하지 않는다. 우회로가 있으면 돌아가고, 없으면 목표가 도달 불가가 되어 다음 규칙이나 5번의 무작위 이동으로 넘어간다.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F06-01 | BFS | 벽을 돌아가는 최단 경로 길이가 손으로 센 값과 같음. 막힌 목표 → `None`. 시작 = 목표 → `[start]`. 같은 거리 목표 둘 중 `(y, x)`가 작은 쪽. 같은 입력을 100번 돌려도 같은 경로 |
| T-F06-02 | Random | 무작위 관측 1,000개에서 고른 행동이 모두 legal_actions 안. 같은 시드 → 같은 행동열. `reset`을 다시 부르면 행동열이 처음부터 반복 |
| T-F06-03 | Greedy 규칙 | 손으로 만든 관측으로: (a) 에너지 25, SUPPLY 거리 2, LOOT 거리 1 → SUPPLY 쪽 이동. (b) 에너지 25, SUPPLY 없음, 인벤토리 0, LOOT 보임 → LOOT 쪽. (c) 에너지 50, 인벤토리 3, EXIT와 더 가까운 LOOT 보임 → EXIT 쪽. (d) 에너지 15, 인벤토리 0, EXIT 보임 → EXIT 쪽. (e) LOOT 칸 위 → `COLLECT`. (f) EXIT 위, 인벤토리 3 → `EXTRACT`. (g) 아무것도 안 보임 → legal MOVE 중 하나. (h) 사방이 막힘 → `WAIT`. (i) 벽 너머라 보이는 칸으로 닿지 않는 LOOT → 도달 불가로 보고 다음 규칙 |
| T-F06-04 | 등록표 | `make_policy("random")`·`("greedy")` 성공. `"planner"` → 사용 가능 목록을 담은 오류. 알 수 없는 파라미터 → 오류 |
| T-F06-05 | import 경계 | `policies/*.py`의 import가 DD-30 허용 목록 안 |
| T-F06-06 | 인스턴스 격리 | 같은 시드 두 인스턴스 A, B: A에만 관측 50개를 넣은 뒤 B의 행동열이 새 인스턴스의 행동열과 같음. `policies/` 코드에 `random.` 모듈 함수 호출이 없음(AST 검사) |

## 완료 기준

인수 테스트 전부, ruff, mypy 통과. PLAN §13 Phase 2의 "공통 정책 인터페이스 및 Agent별 정책 인스턴스", "RandomPolicy, GreedyPolicy, BFS", §14.1 "BFS의 벽 회피, 경로 미발견 및 시작=목표 처리"를 체크한다.

## 인터페이스 (구현)

초안에서 바뀐 점: `AgentPolicy`에 `params`(기본값까지 채운 실제 파라미터, F08 manifest의 `lineup[].params`용)를 더했고, `policy_id`·`version`은 읽기 전용 속성이다. Greedy가 BFS를 한 번만 돌리도록 `bfs_tree()`를 공개하고 `bfs_path()`는 그 위에 얹었다. 등록표 오류는 `PolicyConfigError`(`ValueError` 하위)다.

```python
@dataclass(frozen=True)
class PolicyDecision:
    action: Action
    reason_summary: str | None = None
    metadata: Mapping[str, str | int | bool] = field(default_factory=dict)  # 생성 시 dict 사본, 값은 str·int·bool만

class AgentPolicy(Protocol):
    @property
    def policy_id(self) -> str: ...
    @property
    def version(self) -> str: ...
    @property
    def params(self) -> Mapping[str, str | int | bool]: ...
    def reset(self, *, agent_id: str, seed: int) -> None: ...
    def decide(self, observation: Observation) -> PolicyDecision: ...   # reset 전이면 PolicyNotResetError

def bfs_tree(passable: Callable[[Position], bool], start: Position) -> BfsTree: ...   # .nearest(goals), .path_to(goal)
def bfs_path(passable: Callable[[Position], bool], start: Position,
             goals: Collection[Position]) -> list[Position] | None: ...

def make_policy(policy_id: str, params: Mapping[str, object] | None = None) -> AgentPolicy: ...
def available_policies() -> tuple[str, ...]: ...
def policy_param_names(policy_id: str) -> tuple[str, ...]: ...
```

## 위험·미결정

- Greedy는 기억이 없어서 시야(반경 3) 안에 탈출구가 보여야만 탈출한다. Random과 Greedy 모두 탈출률이 0에 가까우면 E01이 정책 차이를 보여 주지 못한다. F12의 파일럿에서 확인하고 결과를 그대로 기록한다(F12 위험 참고).
