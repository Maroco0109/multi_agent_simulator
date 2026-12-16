"""에피소드 Runner(F07, PLAN §3.1·§5.5, DD-24·26).

`step()` 한 번이 Tick 하나다.

1. Tick 시작 상태 하나에서 모든 ACTIVE Agent의 관측을 먼저 전부 만든다(`build_all`). 어떤 정책도
   다른 정책의 결정이 반영된 상태를 보지 않는다.
2. 정렬된 agent_id 순으로 `decide()`를 부르고 `perf_counter_ns`로 판단 시간을 잰다(DD-26).
   `Exception`은 POLICY_ERROR, 잘못된 반환은 BAD_RETURN으로 기록하고 WAIT을 제출한다(DD-24).
3. `engine.step()`
4. `TickFrame`을 리스너에 전달한다.
5. 상태를 갱신한다. 끝났으면 `EpisodeResult`를 만들어 리스너의 `on_end`에 전달한다.

엔진은 `engine.step`처럼 모듈 속성으로 부른다. 실패 기록 테스트(F08 T-F08-02, F09 T-F09-06)가
`mas_sandbox.core.engine.step`을 바꿔 끼워 예외를 만들기 때문이다.

리스너 호출 시점:
- `on_start(runner)`: 첫 `step()`이 Tick을 처리하기 전에 한 번. `run()` 없이 `step()`만 부르는
  Viewer(F11)에서도 같다. 여기서 난 예외는 `on_error`로 알리지 않는다. 시작하지 못한 기록기가
  이미 있던 디렉터리에 실패 기록을 쓰면 안 되기 때문이다(F08 T-F08-03).
- `on_tick(frame)`: Tick마다. 상태 갱신 전이라 `runner.state`는 아직 Tick 시작 상태다.
- `on_end(result)`: 마지막 Tick의 `on_tick` 뒤에 한 번.
- `on_error(error, last_tick)`: 관측 생성·엔진·`on_tick`에서 예외가 나면 모든 리스너에 알리고
  예외를 다시 던진다. `last_tick`은 마지막으로 끝난 Tick 번호(= `runner.state.tick`)다.
  `KeyboardInterrupt`도 알린 뒤 다시 던진다. 실패한 Runner는 더 진행할 수 없다.
"""

from __future__ import annotations

import reprlib
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from mas_sandbox.core import engine
from mas_sandbox.core.actions import Action
from mas_sandbox.core.engine import TerminationReason, TickResult
from mas_sandbox.core.models import AgentStatus, WorldSpec, WorldState
from mas_sandbox.core.observation import Observation, PublicRules, build_all, public_rules_from
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies import (
    AgentPolicy,
    MetadataValue,
    PolicyConfigError,
    PolicyDecision,
    available_policies,
    make_policy,
)
from mas_sandbox.scenarios.config import ScenarioConfig
from mas_sandbox.scenarios.resource_race import generate_world, score

TEXT_LIMIT = 200
"""`reason_summary`와 `Fallback.detail`의 최대 글자 수(DD-24)."""

FallbackReason = Literal["POLICY_ERROR", "BAD_RETURN"]

_short = reprlib.Repr(maxstring=60, maxother=60).repr
"""잘못된 반환값을 설명할 때 쓰는 repr. 객체의 `__repr__`가 예외를 내도 멈추지 않는다."""


@dataclass(frozen=True)
class Fallback:
    """정책 대신 WAIT을 제출한 이유. `detail`은 예외 타입·메시지나 반환값 설명(200자 이하)."""

    reason: FallbackReason
    detail: str


@dataclass(frozen=True)
class AgentDecisionRecord:
    """Agent 하나의 한 Tick 결정 기록.

    `requested`는 정책이 낸 행동의 `Action.to_dict()`이고, fallback이면 `None`이다. 엔진에 실제로
    제출한 행동은 `TickResult.records`의 `submitted`(fallback이면 WAIT)에 있다. fallback이면
    `reason_summary`는 `None`, `metadata`는 빈 dict다.
    """

    agent_id: str
    policy_id: str
    requested: dict[str, str] | None
    reason_summary: str | None
    metadata: Mapping[str, MetadataValue]
    fallback: Fallback | None
    latency_ns: int


@dataclass(frozen=True)
class TickFrame:
    """Tick 하나에 Runner가 리스너에 넘기는 묶음.

    `decisions`와 `observations`는 이 Tick을 ACTIVE로 시작한 Agent만 agent_id 순으로 담는다.
    """

    result: TickResult
    decisions: tuple[AgentDecisionRecord, ...]
    observations: Mapping[str, Observation]


@dataclass(frozen=True)
class AgentResult:
    """에피소드가 끝난 뒤 Agent 하나의 최종 상태와 점수.

    `survival_ticks`는 ACTIVE로 결정한 Tick 수다(DD-02).
    """

    agent_id: str
    policy_id: str
    status: AgentStatus
    energy: int
    inventory: int
    score: int
    survival_ticks: int


@dataclass(frozen=True)
class EpisodeResult:
    """끝난 에피소드의 요약. `checksums[t - 1]`은 Tick `t` 뒤 상태의 체크섬이다."""

    termination_reason: TerminationReason
    ticks_run: int
    final_checksum: str
    checksums: tuple[str, ...]
    agents: tuple[AgentResult, ...]


class TickListener(Protocol):
    """Runner 진행을 지켜보는 쪽(기록기 F08, Viewer F11). 호출 시점은 모듈 문서를 본다."""

    def on_start(self, runner: EpisodeRunner) -> None: ...

    def on_tick(self, frame: TickFrame) -> None: ...

    def on_end(self, result: EpisodeResult) -> None: ...

    def on_error(self, error: BaseException, last_tick: int) -> None: ...


def _bad_return(decision: object) -> str | None:
    """`decide()`의 반환이 잘못됐으면 그 설명, 맞으면 `None`."""
    if not isinstance(decision, PolicyDecision):
        return f"PolicyDecision이 아닌 {type(decision).__name__} 반환: {_short(decision)}"
    if not isinstance(decision.action, Action):
        action = decision.action
        return f"action이 Action이 아닌 {type(action).__name__}: {_short(action)}"
    if decision.reason_summary is not None and not isinstance(decision.reason_summary, str):
        return f"reason_summary가 str이 아닌 {type(decision.reason_summary).__name__}"
    return None


def _error_detail(error: Exception) -> str:
    try:
        message = str(error)
    except Exception:  # 메시지를 만드는 코드도 정책 코드다. 여기서 멈추지 않는다.
        message = "<메시지를 읽을 수 없음>"
    return f"{type(error).__name__}: {message}"[:TEXT_LIMIT]


class EpisodeRunner:
    """시나리오·시드·좌석별 정책으로 에피소드 하나를 진행한다.

    - 좌석 `i`(1부터)의 Agent `agent_0i`가 `lineup[i - 1]` 정책을 받는다. Agent마다 새 인스턴스를
      만들고 `reset(agent_id, seed=derive_seed(policy_seed, "policy", agent_id))`를 부른다(DD-12).
    - `policy_params`는 정책 id별 파라미터다(`{"greedy": {"low_energy": 25}}`). 그 정책을 쓰는
      모든 좌석에 같은 값이 들어간다. 등록된 정책이면 lineup에 없어도 된다(실험의 여러 lineup이
      같은 설정을 나눠 쓴다).
    - 정책 수가 `scenario.agents`와 다르면 `ValueError`, 알 수 없는 정책·파라미터는
      `PolicyConfigError`(`ValueError` 하위), 시드가 0 이상 2^63 미만 정수가 아니면
      `ValueError`·`TypeError`다.
    """

    def __init__(
        self,
        scenario: ScenarioConfig,
        seed: int,
        lineup: Sequence[str],
        *,
        policy_params: Mapping[str, Mapping[str, object]] | None = None,
        policy_seed: int | None = None,
        listeners: Sequence[TickListener] = (),
    ) -> None:
        if isinstance(lineup, str):
            raise TypeError(f"lineup은 정책 id의 목록이어야 한다: {lineup!r}")
        lineup = tuple(lineup)
        if len(lineup) != scenario.agents:
            raise ValueError(
                f"정책 {len(lineup)}개({', '.join(lineup)})가 "
                f"scenario.agents({scenario.agents})와 다르다"
            )
        params = {policy_id: dict(p) for policy_id, p in (policy_params or {}).items()}
        if unknown := sorted(repr(p) for p in params if p not in available_policies()):
            raise PolicyConfigError(
                f"policy_params에 알 수 없는 정책: {', '.join(unknown)} "
                f"(사용 가능: {', '.join(available_policies())})"
            )

        self.scenario = scenario
        self.seed = seed
        self.policy_seed = seed if policy_seed is None else policy_seed
        self.policy_params: Mapping[str, Mapping[str, object]] = params
        self.spec: WorldSpec
        self.spec, self._state = generate_world(scenario, seed)
        self.public_rules: PublicRules = public_rules_from(
            self.spec, scenario.score.loot, scenario.score.extraction
        )
        self.assignments: Mapping[str, str] = dict(zip(self.spec.agent_ids, lineup, strict=True))
        policies: dict[str, AgentPolicy] = {}
        for agent_id, policy_id in self.assignments.items():
            policy = make_policy(policy_id, params.get(policy_id))
            policy.reset(agent_id=agent_id, seed=derive_seed(self.policy_seed, "policy", agent_id))
            policies[agent_id] = policy
        self.policies: Mapping[str, AgentPolicy] = policies

        self._listeners = tuple(listeners)
        self._started = False
        self._failed = False
        self._checksums: list[str] = []
        self._decisions = dict.fromkeys(self.spec.agent_ids, 0)
        self._result: EpisodeResult | None = None

    @property
    def state(self) -> WorldState:
        """지금까지 끝난 Tick 뒤의 상태. 처음에는 tick 0 초기 상태다."""
        return self._state

    @property
    def done(self) -> bool:
        """에피소드가 끝났으면 참. 실패한 Runner는 `done`이 아니지만 더 진행할 수 없다."""
        return self._result is not None

    @property
    def result(self) -> EpisodeResult | None:
        """끝난 에피소드의 요약. 끝나기 전에는 `None`."""
        return self._result

    def step(self) -> TickFrame:
        """Tick 하나를 진행한다. 끝났거나 실패한 Runner에서 부르면 `RuntimeError`."""
        if self._failed:
            raise RuntimeError("앞선 Tick에서 실패한 에피소드는 더 진행할 수 없다")
        if self._result is not None:
            raise RuntimeError(f"에피소드가 이미 끝났다 (tick {self._state.tick})")
        if not self._started:
            self._started = True
            try:
                for listener in self._listeners:
                    listener.on_start(self)
            except BaseException:
                self._failed = True
                raise

        try:
            observations = build_all(self.spec, self._state, self.public_rules)
            decisions: list[AgentDecisionRecord] = []
            actions: dict[str, Action] = {}
            for agent_id, observation in observations.items():
                record, action = self._decide(agent_id, observation)
                decisions.append(record)
                actions[agent_id] = action
            result = engine.step(self.spec, self._state, actions)
            frame = TickFrame(result=result, decisions=tuple(decisions), observations=observations)
            for listener in self._listeners:
                listener.on_tick(frame)
        except BaseException as error:
            self._failed = True
            self._notify_error(error)
            raise

        self._state = result.state
        self._checksums.append(result.checksum)
        for agent_id in observations:
            self._decisions[agent_id] += 1
        if result.terminated:
            self._result = self._summarize(result)
            for listener in self._listeners:
                listener.on_end(self._result)
        return frame

    def run(self) -> EpisodeResult:
        """끝날 때까지 `step()`을 반복한다. 이미 끝났으면 `RuntimeError`."""
        while True:
            self.step()
            if self._result is not None:
                return self._result

    def _decide(
        self, agent_id: str, observation: Observation
    ) -> tuple[AgentDecisionRecord, Action]:
        policy = self.policies[agent_id]
        policy_id = self.assignments[agent_id]
        fallback: Fallback | None
        start = time.perf_counter_ns()
        try:
            decision: object = policy.decide(observation)
        except Exception as error:  # BaseException(KeyboardInterrupt 등)은 잡지 않는다(DD-24).
            fallback = Fallback("POLICY_ERROR", _error_detail(error))
        else:
            detail = _bad_return(decision)
            fallback = None if detail is None else Fallback("BAD_RETURN", detail[:TEXT_LIMIT])
        latency_ns = time.perf_counter_ns() - start

        if fallback is not None:
            record = AgentDecisionRecord(agent_id, policy_id, None, None, {}, fallback, latency_ns)
            return record, Action.wait()
        assert isinstance(decision, PolicyDecision)  # _bad_return이 확인했다.
        reason = decision.reason_summary
        record = AgentDecisionRecord(
            agent_id=agent_id,
            policy_id=policy_id,
            requested=decision.action.to_dict(),
            reason_summary=None if reason is None else reason[:TEXT_LIMIT],
            # 정책이 돌려준 뒤에 metadata dict를 고쳐도 기록이 바뀌지 않게 복사한다.
            metadata=dict(decision.metadata),
            fallback=None,
            latency_ns=latency_ns,
        )
        return record, decision.action

    def _notify_error(self, error: BaseException) -> None:
        # 한 리스너의 on_error가 실패해도 나머지에 알리고, 원래 예외를 낸다.
        for listener in self._listeners:
            try:
                listener.on_error(error, self._state.tick)
            except Exception as hook_error:
                error.add_note(f"{type(listener).__name__}.on_error 실패: {hook_error!r}")

    def _summarize(self, last: TickResult) -> EpisodeResult:
        assert last.termination_reason is not None  # terminated면 이유가 있다(F05).
        agents = tuple(
            AgentResult(
                agent_id=agent.agent_id,
                policy_id=self.assignments[agent.agent_id],
                status=agent.status,
                energy=agent.energy,
                inventory=agent.inventory,
                score=score(agent, self.scenario.score),
                survival_ticks=self._decisions[agent.agent_id],
            )
            for agent in last.state.agents
        )
        return EpisodeResult(
            termination_reason=last.termination_reason,
            ticks_run=last.tick,
            final_checksum=last.checksum,
            checksums=tuple(self._checksums),
            agents=agents,
        )
