"""CO-01 판단 기록 규격. 정책에는 PolicyInput만 전달한다."""

from dataclasses import asdict, dataclass
from typing import Literal

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Position

SCHEMA = "cooperation.decision.v1"


@dataclass(frozen=True)
class DecisionKey:
    run_id: str
    episode_id: str
    tick: int
    agent_id: str
    sequence: int


@dataclass(frozen=True)
class DecisionRecord:
    key: DecisionKey
    policy_input: PolicyInput
    trigger: str
    goal: str
    target: Position | str | None

    def __post_init__(self) -> None:
        if (self.key.tick, self.key.agent_id) != (
            self.policy_input.tick,
            self.policy_input.agent_id,
        ):
            raise ValueError("판단 키와 관측 불일치")
        if self.goal not in self.policy_input.choices:
            raise ValueError("허용되지 않은 목표")

    def to_json(self) -> str:
        return canonical_json({"schema": SCHEMA, **asdict(self)})


@dataclass(frozen=True)
class DecisionOutcome:
    """판단 구간이 끝난 후 결합하는 개인 지표. 팀 결과는 판별로 한 번만 기록한다."""

    key: DecisionKey
    elapsed_ticks: int
    energy_delta: int
    collisions: int
    carry_ticks: int


@dataclass(frozen=True)
class TeamResult:
    run_id: str
    episode_id: str
    reason: Literal["DELIVERED", "TIMEOUT", "INSUFFICIENT_AGENTS"]

    @property
    def success(self) -> bool:
        return self.reason == "DELIVERED"
