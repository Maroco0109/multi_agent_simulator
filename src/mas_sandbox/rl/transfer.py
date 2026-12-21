"""Frozen Q-policy probes on the 5x5 extraction task (RL-01/02)."""

import argparse
import csv
import hashlib
import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.hybrid import Mode, ReturnRule
from mas_sandbox.rl.qlearning import QLearner, action_key, episode, train
from mas_sandbox.scenarios.config import ScenarioConfig, load_scenario_config
from mas_sandbox.scenarios.maps import parse_map_bytes

TINY = Path("configs/resource_race_tiny.toml")
SEEDS = (42, 43, 44)
TRIALS = range(3000, 3030)


def layouts() -> Iterator[tuple[str, int, int, int]]:
    """Indices are zero-based row-major start, exit and wall positions."""
    yield "base", 0, 24, 12
    for start in (4, 24, 20):
        yield "rotation", start, 24 - start, 12
    for target in (23, 19):
        yield "exit_one_step", 0, target, 12
    for target in (4, 20):
        yield "exit_corner", 0, target, 12
    for wall in range(1, 24):
        if wall != 12:
            yield "wall", 0, 24, wall


def layout(config: ScenarioConfig, start: int, target: int, wall: int) -> ScenarioConfig:
    cells = list("." * 25)
    cells[start], cells[target], cells[wall] = "1", "E", "#"
    data = "".join("".join(cells[i : i + 5]) + "\n" for i in range(0, 25, 5)).encode()
    return replace(
        config, parsed_map=parse_map_bytes(data), map_sha256=hashlib.sha256(data).hexdigest()
    )


@dataclass
class Probe(QLearner):
    force_exit: bool = False
    change: tuple[int, str, str, str] | None = None
    arrived: bool = False
    visited_old: bool = False

    def choose(self, obs: Observation, rng: DeterministicRng, epsilon: float) -> Action:
        self.visited_old |= obs.self_position() == Position(4, 4)
        if Action.extract() in obs.legal_actions:
            self.arrived = True
        proposal = super().choose(obs, rng, epsilon)
        if self.force_exit:
            action, reason = ReturnRule(Mode.EXTRACT).decide(obs, proposal)
            if action != proposal and reason:
                self.change = (obs.tick, reason, action_key(proposal), action_key(action))
            return action
        return proposal


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changes", action="store_true", help="Log overrides as CSV to stderr")
    changes = csv.writer(sys.stderr, lineterminator="\n") if parser.parse_args().changes else None
    if changes:
        changes.writerow(["seed", "exit", "trial", "tick", "reason", "proposal", "action"])
    config = load_scenario_config(TINY)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "condition",
            "start",
            "exit",
            "wall",
            "seed",
            "policy",
            "trials",
            "success",
            "mean_ticks",
            "arrived",
            "visited_old",
        ]
    )
    for seed in SEEDS:
        model = QLearner(seed=seed, version=1)
        train(config, model, 1000)
        for name, start, target, wall in layouts():
            cfg = layout(config, start, target, wall)
            policies = ["Q", "untrained", "Greedy"]
            if name == "exit_one_step":
                policies.append("force_exit")
            for policy in policies:
                successes = ticks = arrivals = old = 0
                for trial in TRIALS:
                    probe = Probe(
                        seed=seed,
                        version=1,
                        force_exit=policy == "force_exit",
                        table=model.table if policy in ("Q", "force_exit") else {},
                    )
                    row = episode(cfg, probe, trial, greedy=policy == "Greedy")
                    if changes and probe.change:
                        changes.writerow([seed, target, trial, *probe.change])
                    successes += int(row["extracted"])
                    ticks += int(row["ticks"])
                    arrivals += probe.arrived
                    old += probe.visited_old
                # Greedy bypasses QLearner.choose, so its visits are not instrumented.
                visits = ("", "") if policy == "Greedy" else (str(arrivals), str(old))
                writer.writerow(
                    [
                        name,
                        start,
                        target,
                        wall,
                        seed,
                        policy,
                        len(TRIALS),
                        successes,
                        ticks / len(TRIALS),
                        *visits,
                    ]
                )


if __name__ == "__main__":
    main()
