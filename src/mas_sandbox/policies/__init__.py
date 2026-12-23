"""Agent 정책과 등록표(F06).

이 패키지는 `core.models`·`core.actions`·`core.observation`·`core.rng` 및
협력 공개 타입(`core.cooperation`)과 BFS(`core.pathfinding`), 표준 라이브러리만
import한다. 엔진·리졸버·시나리오·Runner·기록은 모른다(DD-30, T-F06-05).

`make_policy(policy_id, params)`가 Runner(F07)와 실험(F09)이 정책을 만드는 유일한 입구다.
파라미터 이름은 각 정책 생성자의 키워드 전용 인자에서 읽으므로, 정책을 더할 때는 `_FACTORIES`에
한 줄만 넣는다.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from types import MappingProxyType

from mas_sandbox.policies.base import (
    METADATA_INT_LIMIT,
    AgentPolicy,
    MetadataValue,
    PolicyDecision,
    PolicyNotResetError,
    check_metadata,
)
from mas_sandbox.policies.greedy import (
    AdaptiveFM,
    FrontierGreedy,
    FrontierMemoryGreedy,
    GreedyPolicy,
    MemoryGreedy,
)
from mas_sandbox.policies.llm import LLMPolicy
from mas_sandbox.policies.pathfinding import BfsTree, bfs_path, bfs_tree
from mas_sandbox.policies.planner import PlannerPolicy, StatelessPlanner
from mas_sandbox.policies.random_policy import RandomPolicy
from mas_sandbox.policies.utility import UtilityPolicy

__all__ = [
    "METADATA_INT_LIMIT",
    "AgentPolicy",
    "BfsTree",
    "GreedyPolicy",
    "MetadataValue",
    "PolicyConfigError",
    "PolicyDecision",
    "PolicyNotResetError",
    "RandomPolicy",
    "available_policies",
    "bfs_path",
    "bfs_tree",
    "check_metadata",
    "make_policy",
    "policy_param_names",
]

_FACTORIES: Mapping[str, Callable[..., AgentPolicy]] = MappingProxyType(
    {
        "adaptive_fm": AdaptiveFM,
        "llm": LLMPolicy,
        "random": RandomPolicy,
        "planner": PlannerPolicy,
        "planner_off": StatelessPlanner,
        "utility": UtilityPolicy,
        "greedy": GreedyPolicy,
        "memory_greedy": MemoryGreedy,
        "frontier_greedy": FrontierGreedy,
        "frontier_memory_greedy": FrontierMemoryGreedy,
    }
)


class PolicyConfigError(ValueError):
    """알 수 없는 정책 id, 정책에 없는 파라미터, 범위·타입이 틀린 파라미터."""


def available_policies() -> tuple[str, ...]:
    """등록된 정책 id를 사전 순으로."""
    return tuple(sorted(_FACTORIES))


def _factory(policy_id: str) -> Callable[..., AgentPolicy]:
    if policy_id not in _FACTORIES:
        raise PolicyConfigError(
            f"알 수 없는 정책: {policy_id!r} (사용 가능: {', '.join(available_policies())})"
        )
    return _FACTORIES[policy_id]


def policy_param_names(policy_id: str) -> tuple[str, ...]:
    """`policy_id` 정책이 받는 파라미터 이름(생성자의 키워드 전용 인자, 선언 순)."""
    signature = inspect.signature(_factory(policy_id))
    return tuple(
        p.name for p in signature.parameters.values() if p.kind is inspect.Parameter.KEYWORD_ONLY
    )


def make_policy(policy_id: str, params: Mapping[str, object] | None = None) -> AgentPolicy:
    """등록표에서 정책 인스턴스를 새로 만든다. 호출마다 새 인스턴스다(DD-30).

    알 수 없는 id, 정책에 없는 파라미터, 타입·범위가 틀린 값은 `PolicyConfigError`(`ValueError`의
    하위 클래스)이고, 메시지에 사용 가능한 정책이나 허용 파라미터 목록이 들어간다.
    """
    factory = _factory(policy_id)
    allowed = policy_param_names(policy_id)
    given = dict(params or {})
    unknown = sorted(repr(key) for key in given if key not in allowed)
    if unknown:
        raise PolicyConfigError(
            f"{policy_id} 정책에 없는 파라미터: {', '.join(unknown)} "
            f"(허용: {', '.join(allowed) or '없음'})"
        )
    try:
        return factory(**given)
    except (TypeError, ValueError) as exc:
        raise PolicyConfigError(f"{policy_id} 정책 파라미터 오류: {exc}") from exc
