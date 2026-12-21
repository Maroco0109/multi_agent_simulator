"""RL-04: fixed-map absolute vs relative Q tables on development layouts."""

import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from mas_sandbox.rl.exit_study import StudyLearner
from mas_sandbox.rl.qlearning import episode, train
from mas_sandbox.rl.transfer import TINY, layout, layouts
from mas_sandbox.scenarios.config import load_scenario_config

SEEDS = (11, 22, 33, 44, 55)
STAGES = (0, 100, 500, 1000, 2500, 5000)
TRIALS = range(3000, 3005)


def run(job: tuple[Path, int, str]) -> None:
    out, seed, arm = job
    config = load_scenario_config(TINY)
    model = StudyLearner(seed=seed, version=4 if arm == "C" else 2)
    maps = [
        (name, start, target, wall, layout(config, start, target, wall))
        for name, start, target, wall in layouts()
    ]
    ticks = 0
    elapsed = 0.0
    stages = (0,) if arm == "Greedy" else STAGES
    with (out / f"{arm}-{seed}.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "arm",
                "seed",
                "episodes",
                "train_ticks",
                "states",
                "condition",
                "start",
                "exit",
                "wall",
                "trials",
                "success",
                "eval_ticks",
                "arrived",
                "first_extract",
                "known_extract",
                "decisions",
                "unseen_states",
            ]
        )
        for stage in stages:
            begin = perf_counter()
            ticks += train(config, model, stage - model.episodes)
            elapsed += perf_counter() - begin
            for name, start, target, wall, cfg in maps:
                arrived = instant = known = success = duration = 0
                model.stats.clear()
                for trial in TRIALS:
                    model.exits.clear()
                    row = episode(cfg, model, trial, greedy=arm == "Greedy")
                    success += int(row["extracted"])
                    duration += int(row["ticks"])
                    if model.exits:
                        key, action = next(iter(model.exits))
                        arrived += 1
                        instant += action == "EXTRACT"
                        known += model.extracts[key] > 0
                metrics = [
                    arrived,
                    instant,
                    known,
                    model.stats["decisions"],
                    model.stats["unseen_states"],
                ]
                writer.writerow(
                    [
                        arm,
                        seed,
                        stage,
                        ticks,
                        len(model.table),
                        name,
                        start,
                        target,
                        wall,
                        len(TRIALS),
                        success,
                        duration,
                        *(metrics if arm != "Greedy" else [""] * len(metrics)),
                    ]
                )
    if arm != "Greedy":
        model.save(out / f"{arm}-{seed}.json")
        print(arm, seed, ticks, round(elapsed, 2), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    jobs = [(args.out, s, a) for s in SEEDS for a in ("A", "C", "Greedy")]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, jobs))
    with (args.out / "results.csv").open("x") as combined:
        for i, (out, seed, arm) in enumerate(jobs):
            lines = (out / f"{arm}-{seed}.csv").read_text().splitlines(keepends=True)
            combined.writelines(lines[int(i > 0) :])


if __name__ == "__main__":
    main()
