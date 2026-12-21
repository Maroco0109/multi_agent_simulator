"""Dependency-free simultaneous RL interface over the existing simulation engine."""

from dataclasses import replace

from mas_sandbox.core.actions import Action, Outcome
from mas_sandbox.core.engine import step
from mas_sandbox.core.models import AgentStatus, Direction, ResourceType, WorldState
from mas_sandbox.core.observation import (
    Observation,
    PublicRules,
    build_all,
    build_observation,
    public_rules_from,
)
from mas_sandbox.scenarios.config import ScenarioConfig
from mas_sandbox.scenarios.resource_race import generate_world, score

ACTIONS = tuple(Action.move(d) for d in Direction) + (
    Action.collect(),
    Action.wait(),
    Action.extract(),
)


def ppo_contract() -> dict[str, object]:
    return {
        "version": 2,
        "encoder": "local-7x7-energy-inventory-time",
        "actions": [a.to_dict() for a in ACTIONS],
        "deadline": "terminal",
        "reward": "secured-optional-loot-v1",
    }


def action_mask(observation: Observation) -> tuple[bool, ...]:
    return tuple(action in observation.legal_actions for action in ACTIONS)


class RaceEnv:
    """reset returns active observations; step returns results for agents that acted.

    The game deadline is terminal. Only ADV-04 v1 treated it as truncation.
    Terminal observations are in final_observations. For legacy bootstrap,
    the focal agent is temporarily marked ACTIVE in a copied state to build its
    observation. Simultaneously timed-out peers remain visible for bootstrap.
    Sparse reward is secured scenario score; shaping adds 1 per collected loot.
    """

    def __init__(
        self, config: ScenarioConfig, *, shaped: bool = False, legacy_timeout: bool = False
    ) -> None:
        self.config = config
        self.shaped = shaped
        self.legacy_timeout = legacy_timeout
        self.spec, self.state = generate_world(config, 0)
        self.final_observations: dict[str, Observation] = {}
        self.collisions = 0
        self._ready = False

    def reset(self, seed: int) -> dict[str, Observation]:
        self.spec, self.state = generate_world(self.config, seed)
        self.final_observations = {}
        self.collisions = 0
        self._ready = True
        return build_all(self.spec, self.state, self._rules())

    def _rules(self) -> PublicRules:
        return public_rules_from(self.spec, self.config.score.loot, self.config.score.extraction)

    def step(
        self, actions: dict[str, Action]
    ) -> tuple[
        dict[str, Observation], dict[str, float], dict[str, bool], dict[str, bool], dict[str, int]
    ]:
        if not self._ready or not self.state.active_ids():
            raise RuntimeError("reset required before stepping a finished environment")
        acting = self.state.active_ids()
        if set(actions) != set(acting):
            raise ValueError("actions must contain exactly the active agent IDs")
        result = step(self.spec, self.state, actions)
        self.collisions += sum(r.outcome is Outcome.COLLISION_LOST for r in result.records)
        self.state = result.state
        rewards: dict[str, float] = {}
        terminations: dict[str, bool] = {}
        truncations: dict[str, bool] = {}
        scores: dict[str, int] = {}
        self.final_observations = {}
        records = {r.agent_id: r for r in result.records}
        for agent_id in acting:
            agent = self.state.agent(agent_id)
            scores[agent_id] = score(agent, self.config.score)
            rewards[agent_id] = float(scores[agent_id]) + (
                1.0 if self.shaped and records[agent_id].collected is ResourceType.LOOT else 0.0
            )
            truncations[agent_id] = self.legacy_timeout and agent.status is AgentStatus.TIMED_OUT
            terminations[agent_id] = (
                agent.status is not AgentStatus.ACTIVE and not truncations[agent_id]
            )
            if terminations[agent_id] or truncations[agent_id]:
                view_state = WorldState.create(
                    self.state.tick,
                    [
                        replace(a, status=AgentStatus.ACTIVE)
                        if a.agent_id == agent_id or a.status is AgentStatus.TIMED_OUT
                        else a
                        for a in self.state.agents
                    ],
                    self.state.resources,
                )
                self.final_observations[agent_id] = build_observation(
                    self.spec, view_state, agent_id, self._rules()
                )
        observations = build_all(self.spec, self.state, self._rules())
        return observations, rewards, terminations, truncations, scores
