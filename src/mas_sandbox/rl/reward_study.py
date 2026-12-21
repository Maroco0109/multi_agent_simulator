"""RL-07: compare training-only exploration rewards under the RL-06 mixed schedule."""

import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Position, TileType
from mas_sandbox.core.observation import Observation
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.curriculum import INTERVAL, LIMIT, Progress, advance, contract, restore, save
from mas_sandbox.rl.curriculum_maps import Stage, build_maps
from mas_sandbox.rl.qlearning import Bonus, QLearner, episode
from mas_sandbox.rl.relative_study import SEEDS, TRIALS


@dataclass
class Trace(QLearner):
    positions: set[Position] = field(default_factory=set)
    first_seen: int = 0
    first_arrival: int = 0
    revisits: int = 0
    previous: Position | None = None

    def choose(self, obs: Observation, rng: DeterministicRng, epsilon: float) -> Action:
        pos = obs.self_position()
        if pos != self.previous:
            self.revisits += pos in self.positions
            self.positions.add(pos)
            self.previous = pos
        if not self.first_seen and any(t.tile is TileType.EXIT for t in obs.visible_tiles):
            self.first_seen = obs.tick
        if not self.first_arrival and Action.extract() in obs.legal_actions:
            self.first_arrival = obs.tick
        return super().choose(obs, rng, epsilon)


def run(job: tuple[Path, int, Bonus, tuple[Stage, ...]]) -> None:
    out, seed, mode, stages = job
    model = QLearner(seed=seed, version=4)
    state = Progress()
    signature = contract(stages, seed, f"mixed-{mode}-v1")
    path = out / f"{mode}-{seed}.json"
    for boundary in range(INTERVAL, LIMIT + 1, INTERVAL):
        advance(model, state, stages, True, boundary, LIMIT, bonus=mode)
        save(path, model, state, signature)
        model, state = restore(path, signature)
    with path.with_suffix(".csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        for level, stage in enumerate(stages, 1):
            for index, cfg in enumerate(stage.audit):
                for trial in TRIALS:
                    probe = Trace(seed=seed, version=model.version, table=model.table)
                    row = episode(cfg, probe, trial, diagnostics=True)
                    writer.writerow(
                        [
                            mode,
                            seed,
                            level,
                            index,
                            trial,
                            int(row["score"]),
                            int(row["extracted"]),
                            int(row["exhausted"]),
                            int(row["timeout"]),
                            int(row["ticks"]),
                            probe.first_seen or "",
                            probe.first_arrival or "",
                            probe.revisits,
                            len(probe.positions),
                        ]
                    )
    print(mode, seed, state.ticks, model.episodes, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    stages = build_maps()
    args.out.mkdir(parents=True, exist_ok=False)
    jobs = [(args.out, s, mode, stages) for s in SEEDS for mode in Bonus]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, jobs))
    with (args.out / "results.csv").open("x") as f:
        f.write(
            "mode,seed,level,map,trial,score,success,exhausted,timeout,ticks,seen,arrival,revisits,unique_cells\n"
        )
        for out, seed, mode, _ in jobs:
            f.write((out / f"{mode}-{seed}.csv").read_text())


if __name__ == "__main__":
    main()
