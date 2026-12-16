"""F06 통합 확인: 초안 맵에서 정책 + 관측 + 엔진으로 에피소드를 끝까지 돌린다.

Runner(F07)가 생기기 전이라 루프를 테스트 안에서 직접 돈다(관측 전부 생성 → agent_id 순 decide →
`engine.step`). 확인하는 것:
- 정책이 낸 행동은 모두 그 관측의 legal_actions 안이고, 엔진 결과는 SUCCESS 또는
  COLLISION_LOST뿐이다(DD-09 보장이 실제 에피소드에서도 성립).
- 에피소드는 `max_ticks` 안에 끝나고, 같은 시드면 체크섬 열이 같다.
"""

from pathlib import Path

import pytest

from mas_sandbox.core.actions import Outcome
from mas_sandbox.core.engine import step
from mas_sandbox.core.models import AgentStatus
from mas_sandbox.core.observation import build_all, public_rules_from
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies import make_policy
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "resource_race.toml"
LINEUPS = (("greedy", "greedy", "random"), ("random", "random", "random"))


def run_episode(
    seed: int, lineup: tuple[str, ...]
) -> tuple[list[str], dict[str, AgentStatus], set[Outcome]]:
    config = load_scenario_config(CONFIG)
    spec, state = generate_world(config, seed)
    rules = public_rules_from(spec, config.score.loot, config.score.extraction)
    policies = {}
    for agent_id, policy_id in zip(spec.agent_ids, lineup, strict=True):
        policy = make_policy(policy_id)
        policy.reset(agent_id=agent_id, seed=derive_seed(seed, "policy", agent_id))
        policies[agent_id] = policy

    checksums: list[str] = []
    outcomes: set[Outcome] = set()
    while True:
        observations = build_all(spec, state, rules)
        actions = {}
        for agent_id, observation in observations.items():
            decision = policies[agent_id].decide(observation)
            assert decision.action in observation.legal_actions, (seed, agent_id, decision)
            actions[agent_id] = decision.action
        result = step(spec, state, actions)
        outcomes.update(record.outcome for record in result.records)
        checksums.append(result.checksum)
        state = result.state
        if result.terminated:
            break

    assert len(checksums) <= spec.rules.max_ticks
    return checksums, {a.agent_id: a.status for a in state.agents}, outcomes


@pytest.mark.parametrize("lineup", LINEUPS, ids=lambda lineup: "-".join(lineup))
def test_policy_episodes_run_to_end_with_only_legal_actions(lineup: tuple[str, ...]) -> None:
    statuses: list[AgentStatus] = []
    outcomes: set[Outcome] = set()
    for seed in range(10):
        _, final, seen = run_episode(seed, lineup)
        assert AgentStatus.ACTIVE not in final.values()
        statuses.extend(final.values())
        outcomes |= seen

    assert outcomes <= {Outcome.SUCCESS, Outcome.COLLISION_LOST}
    assert Outcome.SUCCESS in outcomes
    if "greedy" in lineup:
        # 빈 통과가 아니도록: Greedy가 있는 배치에서는 탈출이 실제로 일어난다.
        assert AgentStatus.EXTRACTED in statuses


def test_same_seed_same_checksums() -> None:
    first = run_episode(42, ("greedy", "greedy", "random"))
    second = run_episode(42, ("greedy", "greedy", "random"))

    assert first == second
    assert run_episode(43, ("greedy", "greedy", "random"))[0] != first[0]
