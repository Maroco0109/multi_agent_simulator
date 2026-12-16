"""RandomPolicy: 관측의 legal_actions 중 하나를 시드 난수로 고른다(F06, PLAN §7.2).

모듈 이름을 `random.py`로 두지 않는 이유: 표준 라이브러리 `random`과 이름이 같아 읽는 사람과
도구가 헷갈린다(PLAN §11). 난수는 인스턴스별 `DeterministicRng`만 쓴다(DD-30).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.base import MetadataValue, PolicyDecision, PolicyNotResetError


class RandomPolicy:
    """무작위 기준선. legal_actions에는 항상 WAIT이 있으므로 고를 행동이 없는 경우는 없다."""

    policy_id: Final = "random"
    version: Final = "1"

    def __init__(self) -> None:
        self._rng: DeterministicRng | None = None

    @property
    def params(self) -> Mapping[str, MetadataValue]:
        return {}

    def reset(self, *, agent_id: str, seed: int) -> None:
        self._rng = DeterministicRng(seed)

    def decide(self, observation: Observation) -> PolicyDecision:
        if self._rng is None:
            raise PolicyNotResetError("reset()을 먼저 불러야 한다")
        return PolicyDecision(self._rng.choice(observation.legal_actions))
