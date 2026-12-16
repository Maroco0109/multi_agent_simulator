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
from typing import Protocol

from mas_sandbox.core.actions import Action
from mas_sandbox.core.observation import Observation

type MetadataValue = str | int | bool
"""`PolicyDecision.metadata`와 `AgentPolicy.params`의 값 타입. 정규화 JSON(DD-13)으로 쓸 수 있다."""

METADATA_INT_LIMIT = 1 << 63
"""metadata의 int 값은 `-2^63` 이상 `2^63` 미만이다. 아주 큰 int는 `json.dumps`가 거절한다."""


def check_metadata(metadata: Mapping[str, MetadataValue]) -> dict[str, MetadataValue]:
    """metadata를 새 dict로 복사하며 검사한다. 키가 `str`이 아니거나 값이 `str`·`int`·`bool`이
    아니면 `TypeError`, int가 `METADATA_INT_LIMIT` 범위 밖이면 `ValueError`.

    `PolicyDecision` 생성자와 Runner(F07)가 같이 쓴다. Runner는 정책이 결정을 만든 뒤 dict를
    고친 경우까지 잡으려고 기록할 때 다시 검사한다.
    """
    copied = dict(metadata)
    for key, value in copied.items():
        if not isinstance(key, str):
            raise TypeError(f"metadata 키는 str이어야 한다: {key!r}")
        if not isinstance(value, str | int):  # bool은 int의 하위 클래스
            raise TypeError(f"metadata[{key!r}]는 str·int·bool이어야 한다: {value!r}")
        if isinstance(value, int) and not -METADATA_INT_LIMIT <= value < METADATA_INT_LIMIT:
            raise ValueError(f"metadata[{key!r}]는 -2^63 이상 2^63 미만이어야 한다")
    return copied


@dataclass(frozen=True)
class PolicyDecision:
    """정책이 한 Tick에 내는 결정.

    `reason_summary`는 사람이 읽는 짧은 설명이다(Runner가 200자로 자른다, DD-24). `metadata`는
    생성할 때 새 dict로 복사한다. 기록된 뒤에 정책이 원본 dict를 고쳐도 결정이 바뀌지 않는다.
    읽기 전용 프록시(`MappingProxyType`)를 쓰지 않는 이유는 pickle·`copy.deepcopy`·
    `dataclasses.asdict`가 깨지기 때문이다(F07·F08이 기록을 복사·직렬화한다).

    `metadata`는 `check_metadata()`로 검사한다(키는 `str`, 값은 `str`·`int`·`bool`, int는 64비트
    범위). float 등은 실행 기록(F08)의 정규화 JSON이 거절하므로, 기록 단계가 아니라 `decide()`
    안에서 오류가 나게 해 Runner가 POLICY_ERROR로 처리하게 한다(DD-24). `action`의 타입은
    검사하지 않는다(Runner가 BAD_RETURN으로 가른다).
    """

    action: Action
    reason_summary: str | None = None
    metadata: Mapping[str, MetadataValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", check_metadata(self.metadata))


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
