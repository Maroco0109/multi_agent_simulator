"""Frozen RL-11 evaluation on the 100 reserved RL-05 layouts."""

import argparse
import csv
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from mas_sandbox.core.actions import Action
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.qlearning import QLearner, action_key, episode, state_key
from mas_sandbox.rl.relative_study import SEEDS, TRIALS
from mas_sandbox.rl.reward_study import Trace
from mas_sandbox.rl.splits import generate
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config

CANDIDATES = {
    **{a: f"runs/rl05-study/{a}" for a in "ABCD"},
    "staged": "runs/rl06-study/staged",
    "mixed": "runs/rl06-study/mixed",
    "discovery": "runs/rl07-study/discovery",
    "visit": "runs/rl07-study/visit",
}
FIELDS = (
    "policy,seed,map,trial,success,ticks,seen,arrived,exhausted,timeout,"
    "decisions,unknown_states,unknown_actions,efficiency"
).split(",")


@dataclass
class Audit(Trace):
    decisions: int = 0
    unknown_states: int = 0
    unknown_actions: int = 0

    def choose(self, obs: Observation, rng: DeterministicRng, epsilon: float) -> Action:
        self.decisions += 1
        key = state_key(obs, self.version)
        self.unknown_states += key not in self.table
        action = super().choose(obs, rng, epsilon)
        self.unknown_actions += action_key(action) not in self.table.get(key, {})
        return action


def run(job):
    name, seed = job
    config = load_scenario_config(TINY)
    split = generate(config)
    model = (
        QLearner.load(Path(f"{CANDIDATES[name]}-{seed}.json"))
        if name not in ("Greedy", "untrained")
        else QLearner(seed=seed)
    )
    before = json.dumps(model.table, sort_keys=True)
    rows = []
    for i, entry in enumerate(split.final):
        cfg = layout(config, *entry.cells)
        for trial in TRIALS:
            probe = Audit(seed=seed, version=model.version, table=model.table)
            r = episode(cfg, probe, trial, greedy=name == "Greedy", diagnostics=True)
            rows.append(
                [
                    name,
                    seed,
                    i,
                    trial,
                    int(r["extracted"]),
                    int(r["ticks"]),
                    int(bool(probe.first_seen)) if name != "Greedy" else "",
                    int(bool(probe.first_arrival)) if name != "Greedy" else "",
                    int(r["exhausted"]),
                    int(r["timeout"]),
                    probe.decisions if name != "Greedy" else "",
                    probe.unknown_states if name != "Greedy" else "",
                    probe.unknown_actions if name != "Greedy" else "",
                    (entry.moves + 1) / r["ticks"] if r["extracted"] else "",
                ]
            )
    if before != json.dumps(model.table, sort_keys=True):
        raise ValueError("Evaluation mutated a frozen Q table")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    split = generate(load_scenario_config(TINY))
    artifacts = {
        f"{name}-{seed}": hashlib.sha256(Path(f"{prefix}-{seed}.json").read_bytes()).hexdigest()
        for name, prefix in CANDIDATES.items()
        for seed in SEEDS
    }
    (args.out / "manifest.json").write_text(
        json.dumps(
            dict(
                split=split.digest(), checkpoints=artifacts, trials=list(TRIALS), seeds=list(SEEDS)
            ),
            indent=2,
        )
        + "\n"
    )
    with (args.out / "maps.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["map", "start", "exit", "wall", "moves", "sha256"])
        for i, e in enumerate(split.final):
            writer.writerow([i, *e.cells, e.moves, e.digest])
    with ProcessPoolExecutor(max_workers=4) as pool, (args.out / "results.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(FIELDS)
        for rows in pool.map(
            run, [(a, s) for a in (*CANDIDATES, "Greedy", "untrained") for s in SEEDS]
        ):
            writer.writerows(rows)


if __name__ == "__main__":
    main()
