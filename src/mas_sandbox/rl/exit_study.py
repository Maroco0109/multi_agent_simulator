"""RL-03: paired on-exit ablation. No rule override during evaluation."""

import csv
import sys
from collections import Counter
from dataclasses import dataclass, field

from mas_sandbox.core.actions import Action
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.qlearning import QLearner, action_key, episode, state_key, train
from mas_sandbox.rl.transfer import SEEDS, TINY, TRIALS, layout, layouts
from mas_sandbox.scenarios.config import load_scenario_config


@dataclass
class StudyLearner(QLearner):
    # Separate training frequencies from Q values: a learned zero is not an unseen pair.
    extracts: Counter[str] = field(default_factory=Counter)
    stats: Counter[str] = field(default_factory=Counter)
    exits: Counter[tuple[str, str]] = field(default_factory=Counter)

    def update(
        self,
        obs: Observation,
        action: Action,
        reward: float,
        next_obs: Observation,
        terminated: bool,
    ) -> None:
        super().update(obs, action, reward, next_obs, terminated)
        if action == Action.extract():
            self.extracts[state_key(obs, self.version)] += 1

    def choose(self, obs: Observation, rng: DeterministicRng, epsilon: float) -> Action:
        action = super().choose(obs, rng, epsilon)
        if epsilon != 0:
            return action
        key = state_key(obs, self.version)
        values = self.table.get(key, {})
        self.stats["decisions"] += 1
        self.stats["unseen_states"] += key not in self.table
        self.stats["unseen_pairs"] += sum(action_key(a) not in values for a in obs.legal_actions)
        self.stats["pairs"] += len(obs.legal_actions)
        if Action.extract() in obs.legal_actions:
            self.exits[key, action_key(action)] += 1
        return action


def main() -> None:
    config = load_scenario_config(TINY)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "version",
            "seed",
            "exit",
            "trial",
            "success",
            "ticks",
            "decisions",
            "unseen_states",
            "pairs",
            "unseen_pairs",
            "first_exit_state",
            "first_action",
            "extract_updates",
            "extract_q",
            "exit_decisions",
        ]
    )
    for seed in SEEDS:
        for version in (2, 3):
            model = StudyLearner(seed=seed, version=version)
            train(config, model, 1000)
            for name, start, target, wall in layouts():
                if name not in ("base", "exit_one_step"):
                    continue
                cfg = layout(config, start, target, wall)
                for trial in TRIALS:
                    model.stats.clear()
                    model.exits.clear()
                    row = episode(cfg, model, trial)
                    stats = model.stats
                    first = next(iter(model.exits), None)
                    arrival: list[object] = [""] * 4
                    if first:
                        key, action = first
                        arrival = [
                            key,
                            action,
                            model.extracts[key],
                            model.table.get(key, {}).get("EXTRACT", 0.0),
                        ]
                    writer.writerow(
                        [
                            version,
                            seed,
                            target,
                            trial,
                            int(row["extracted"]),
                            int(row["ticks"]),
                            stats["decisions"],
                            stats["unseen_states"],
                            stats["pairs"],
                            stats["unseen_pairs"],
                            *arrival,
                            model.exits.total(),
                        ]
                    )


if __name__ == "__main__":
    main()
