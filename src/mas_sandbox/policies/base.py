"""정책 공통 인터페이스(F06, PLAN §7.1, DD-24·30).

정책은 `Observation`만 받아 행동을 고른다. 엔진·리졸버·시나리오·Runner를 모르고(DD-30의 import
경계), 상태는 인스턴스 속성에만 둔다. 난수는 `reset()`에서 받은 시드로 만든 인스턴스별
`DeterministicRng`만 쓴다. 전역 `random`이나 클래스·모듈 수준 가변 상태는 정책 사이의 숨은
통신 채널이 되고 호출 순서에 따라 결과를 바꾸기 때문이다.

정책 예외와 잘못된 반환 처리는 Runner(F07, DD-24)의 일이다. 정책은 예외를 삼키지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol

from mas_sandbox.core.actions import Action
from mas_sandbox.core.observation import Observation

type MetadataValue = str | int | bool
"""`PolicyDecision.metadata`와 `AgentPolicy.params`의 값 타입. 정규화 JSON(DD-13)으로 쓸 수 있다."""


@dataclass(frozen=True)
class PolicyDecision:
    """정책이 한 Tick에 내는 결정.

    `reason_summary`는 사람이 읽는 짧은 설명이다(Runner가 200자로 자른다, DD-24). `metadata`는
    생성할 때 읽기 전용 사본으로 바꾼다. 기록된 뒤에 정책이 원본 dict를 고쳐도 결정이 바뀌지 않는다.
    """

    action: Action
    reason_summary: str | None = None
    metadata: Mapping[str, MetadataValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


class AgentPolicy(Protocol):
    """Agent 하나의 정책 인스턴스. Runner는 Agent마다 새 인스턴스를 만든다.

    - `policy_id`·`version`·`params`는 실행 기록(manifest)에 남는다. `params`는 기본값까지 채운
      실제 파라미터다.
    - `reset()`은 에피소드 시작마다 부른다. 같은 `seed`로 다시 부르면 그 뒤 결정이 처음부터
      똑같이 반복되어야 한다.
    - `decide()`는 `reset()` 뒤에만 부른다.
    """

    @property
    def policy_id(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def params(self) -> Mapping[str, MetadataValue]: ...

    def reset(self, *, agent_id: str, seed: int) -> None: ...

    def decide(self, observation: Observation) -> PolicyDecision: ...


class PolicyNotResetError(RuntimeError):
    """`reset()`을 부르기 전에 `decide()`를 불렀다."""
