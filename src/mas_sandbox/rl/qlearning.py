"""Dependency-free tabular Q-learning on the real simulation core.

The tiny curriculum teaches extraction, without loot. State uses observable position,
energy and inventory; it is a compact, aliased representation of partial observations.
Episode-index-derived RNG makes checkpoint resume identical to uninterrupted training.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from tempfile import NamedTemporaryFile

from mas_sandbox.core.actions import CANDIDATE_ACTIONS, Action
from mas_sandbox.core.engine import step
from mas_sandbox.core.models import AgentStatus, Position, TileType
from mas_sandbox.core.observation import Observation, build_observation, public_rules_from
from mas_sandbox.core.rng import SEED_LIMIT, DeterministicRng, derive_seed
from mas_sandbox.policies.greedy import GreedyPolicy
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world, score

ENCODINGS = {
    1: "xy-energy-inventory",
    2: "xy-energy-inventory-time",
    3: "xy-energy-inventory-time-on-exit",
    4: "visible-on-exit-dx-dy-energy-inventory-time",
}


def state_key(obs: Observation, version: int = 2) -> str:
    me = obs.self_state
    if version == 4:
        # Observation tiles are ordered by (y, x), also breaking equal-distance ties.
        offsets = (
            (t.position.x - me.position.x, t.position.y - me.position.y)
            for t in obs.visible_tiles
            if t.tile is TileType.EXIT
        )
        nearest = min(offsets, key=lambda d: abs(d[0]) + abs(d[1]), default=None)
        location = (
            "0,0,?,?"
            if nearest is None
            else f"1,{int(nearest == (0, 0))},{nearest[0]},{nearest[1]}"
        )
        return f"{location},{me.energy},{me.inventory},{obs.public_rules.max_ticks - obs.tick + 1}"
    key = f"{me.position.x},{me.position.y},{me.energy},{me.inventory}"
    if version == 1:
        return key
    key = f"{key},{obs.public_rules.max_ticks - obs.tick + 1}"
    if version == 3:
        return f"{key},{int(obs.tile_at(me.position) is TileType.EXIT)}"
    if version != 2:
        raise ValueError("Unsupported Q encoding")
    return key


def action_key(action: Action) -> str:
    return action.type.name + (":" + action.direction.name if action.direction else "")


@dataclass
class QLearner:
    seed: int = 42
    episodes: int = 0
    table: dict[str, dict[str, float]] = field(default_factory=dict)

    scenario: str | None = None
    version: int = 2

    def choose(self, obs: Observation, rng: DeterministicRng, epsilon: float) -> Action:
        legal = obs.legal_actions
        values = self.table.get(state_key(obs, self.version), {})
        if rng.randbelow(1_000_000) < epsilon * 1_000_000:
            return rng.choice(legal)
        best = max(values.get(action_key(a), 0.0) for a in legal)
        return rng.choice([a for a in legal if values.get(action_key(a), 0.0) == best])

    def update(
        self,
        obs: Observation,
        action: Action,
        reward: float,
        next_obs: Observation,
        terminated: bool,
    ) -> None:
        values = self.table.setdefault(state_key(obs, self.version), {})
        key = action_key(action)
        following = self.table.get(state_key(next_obs, self.version), {})
        bootstrap = (
            0.0
            if terminated
            else max(
                (following.get(action_key(a), 0.0) for a in next_obs.legal_actions), default=0.0
            )
        )
        old = values.get(key, 0.0)
        values[key] = old + 0.25 * (reward + 0.99 * bootstrap - old)

    def validate(self) -> None:
        """Reject invalid persistence data before reading policy values or replacing a file."""
        if (
            type(self.version) is not int
            or self.version not in ENCODINGS
            or type(self.seed) is not int
            or not 0 <= self.seed < SEED_LIMIT
            or type(self.episodes) is not int
            or self.episodes < 0
            or (self.scenario is not None and not isinstance(self.scenario, str))
            or not isinstance(self.table, dict)
        ):
            raise ValueError("Invalid checkpoint data")
        actions = {action_key(a) for a in CANDIDATE_ACTIONS}
        for state, values in self.table.items():
            if not isinstance(state, str) or not isinstance(values, dict):
                raise ValueError("Invalid checkpoint table")
            for action, value in values.items():
                if (
                    action not in actions
                    or type(value) not in (int, float)
                    or not -float("inf") < value < float("inf")
                ):
                    raise ValueError("Invalid checkpoint Q value")

    def save(self, path: Path) -> None:
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "version": self.version,
                "scenario": self.scenario,
                "encoding": ENCODINGS[self.version],
                "alpha": 0.25,
                "gamma": 0.99,
                "seed": self.seed,
                "episodes": self.episodes,
                "table": self.table,
            },
            sort_keys=True,
        )
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            temporary.write_text(payload)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path, *, expected_sha256: str | None = None) -> QLearner:
        payload = path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(payload).hexdigest() != expected_sha256:
            raise ValueError(f"Frozen checkpoint mismatch: {path.name}")
        data = json.loads(payload)
        version = data.get("version") if isinstance(data, dict) else None
        if type(version) is not int or version not in ENCODINGS:
            raise ValueError("Unsupported checkpoint")
        expected = {"encoding": ENCODINGS[version], "alpha": 0.25, "gamma": 0.99}
        if any(
            type(data.get(key)) is not type(value) or data.get(key) != value
            for key, value in expected.items()
        ):
            raise ValueError("Unsupported checkpoint")
        if not {"seed", "episodes", "table", "scenario"} <= data.keys():
            raise ValueError("Incomplete checkpoint")
        model = cls(data["seed"], data["episodes"], data["table"], data["scenario"], version)
        model.validate()
        return model


class Bonus(StrEnum):
    BASE = "base"
    DISCOVERY = "discovery"
    VISIT = "visit"


@dataclass
class Exploration:
    """Per-episode memory used only for training rewards, never as policy input."""

    visited: set[Position] = field(default_factory=set)
    seen_exit: bool = False

    def observe(self, obs: Observation, mode: Bonus) -> float:
        if mode == Bonus.VISIT and obs.self_position() not in self.visited:
            self.visited.add(obs.self_position())
            return 0.1
        if (
            mode == Bonus.DISCOVERY
            and not self.seen_exit
            and any(t.tile is TileType.EXIT for t in obs.visible_tiles)
        ):
            self.seen_exit = True
            return 2.0
        return 0.0


def episode(
    config: ScenarioConfig,
    model: QLearner,
    seed: int,
    *,
    training: bool = False,
    greedy: bool = False,
    training_budget: tuple[int, int] | None = None,
    bonus: Bonus = Bonus.BASE,
    diagnostics: bool = False,
) -> dict[str, float]:
    if config.agents != 1:
        raise ValueError("Tabular curriculum requires one agent")
    # Optional global tick schedule for RL-06. Budget cutoff is not a game terminal.
    if training_budget is not None:
        used, limit = training_budget
        if not training or not 0 <= used < limit:
            raise ValueError("Invalid training tick budget")
    spec, state = generate_world(config, seed)
    agent_id = spec.agent_ids[0]
    rules = public_rules_from(spec, config.score.loot, config.score.extraction)
    rng = DeterministicRng(derive_seed(model.seed, seed, "actions"))
    baseline = GreedyPolicy()
    baseline.reset(agent_id=agent_id, seed=derive_seed(model.seed, seed, "actions"))
    if bonus != Bonus.BASE and not training:
        raise ValueError("Exploration bonuses require training")
    exploration = Exploration() if bonus != Bonus.BASE else None
    total_reward = 0.0
    while state.agent(agent_id).status is AgentStatus.ACTIVE:
        obs = build_observation(spec, state, agent_id, rules)
        epsilon = max(0.05, 0.8 * (0.999**model.episodes)) if training else 0.0
        if training_budget is not None:
            elapsed = used + state.tick
            if elapsed >= limit:
                break
            epsilon = max(0.05, 0.8 * 0.999 ** (elapsed / 15))
        action = baseline.decide(obs).action if greedy else model.choose(obs, rng, epsilon)
        result = step(spec, state, {agent_id: action})
        state = result.state
        agent = state.agent(agent_id)
        terminated = agent.status in (AgentStatus.EXTRACTED, AgentStatus.EXHAUSTED) or (
            agent.status is AgentStatus.TIMED_OUT and model.version != 1
        )
        reward = (
            float(score(agent, config.score)) if agent.status is AgentStatus.EXTRACTED else -0.1
        )
        if agent.status is AgentStatus.EXHAUSTED:
            reward -= 1
        if training:
            next_state = state
            if agent.status is AgentStatus.TIMED_OUT and model.version == 1:
                next_state = replace(state, agents=(replace(agent, status=AgentStatus.ACTIVE),))
            next_obs = obs if terminated else build_observation(spec, next_state, agent_id, rules)
            if exploration is not None and not terminated:
                if obs.tick == 1:
                    exploration.observe(obs, bonus)  # Prime without paying for the initial view.
                reward += exploration.observe(next_obs, bonus)
            model.update(obs, action, reward, next_obs, terminated)
        total_reward += reward
    metrics = {
        "score": float(score(state.agent(agent_id), config.score)),
        "extracted": float(state.agent(agent_id).status is AgentStatus.EXTRACTED),
        "reward": total_reward,
        "ticks": float(state.tick),
    }

    if diagnostics:
        metrics["exhausted"] = float(agent.status is AgentStatus.EXHAUSTED)
        metrics["timeout"] = float(agent.status is AgentStatus.TIMED_OUT)
    return metrics


def train(config: ScenarioConfig, model: QLearner, count: int) -> int:
    fingerprint = json.dumps([config.map_sha256, config.to_dict()], sort_keys=True)
    if model.scenario is not None and model.scenario != fingerprint:
        raise ValueError("checkpoint configuration mismatch")
    model.scenario = fingerprint
    ticks = 0
    for _ in range(count):
        # Repeated independent training worlds stay separate from validation worlds.
        ticks += int(episode(config, model, 100_000 + model.episodes, training=True)["ticks"])
        model.episodes += 1
    return ticks


def evaluate(config: ScenarioConfig, model: QLearner, *, greedy: bool = False) -> dict[str, float]:
    rows = [episode(config, model, seed, greedy=greedy) for seed in range(3000, 3030)]
    return {k: statistics.fmean(row[k] for row in rows) for k in rows[0]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/resource_race_tiny.toml"))
    parser.add_argument("--episodes", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    encoding = parser.add_mutually_exclusive_group()
    encoding.add_argument(
        "--on-exit",
        dest="version",
        action="store_const",
        const=3,
        help="Include the current exit tile in the state key",
    )
    encoding.add_argument(
        "--relative-exit",
        dest="version",
        action="store_const",
        const=4,
        help="Use visible exit offsets instead of absolute coordinates",
    )
    args = parser.parse_args()
    if args.episodes < 0:
        parser.error("episodes must be nonnegative")
    if args.checkpoint.exists() and not args.resume:
        parser.error("choose a new checkpoint or --resume")
    config = load_scenario_config(args.config)
    model = (
        QLearner.load(args.checkpoint)
        if args.resume
        else QLearner(seed=args.seed, version=args.version or 2)
    )
    if args.version is not None and model.version != args.version:
        parser.error("checkpoint encoding mismatch")
    before = evaluate(config, model)
    train(config, model, args.episodes)
    model.save(args.checkpoint)
    print(
        json.dumps(
            {
                "episodes": model.episodes,
                "states": len(model.table),
                "before": before,
                "after": evaluate(config, QLearner.load(args.checkpoint)),
                "greedy": evaluate(config, QLearner(seed=model.seed), greedy=True),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
