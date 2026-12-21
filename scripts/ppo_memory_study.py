"""RL-09: train paired PPO memory ablations, then time frozen actors serially."""

import argparse
import csv
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean

import ppo
import torch
from ppo_study import SEEDS, ObservedRace, actor_for, panel, train_seed

from mas_sandbox.rl.ppo_memory import WIDTH
from mas_sandbox.scenarios.config import load_scenario_config


def evaluate(out, dest):
    torch.set_num_threads(1)
    base = load_scenario_config(Path("configs/resource_race.toml"))
    envs = {
        "fresh": ObservedRace(base),
        "rooms": ObservedRace(load_scenario_config(Path("configs/resource_race_rooms.toml"))),
    }
    with dest.open("x") as f, torch.random.fork_rng(devices=[]):
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "mode",
                "seed",
                "ticks",
                "group",
                "world",
                "action_seed",
                "score",
                "escaped",
                "secured",
                "duration",
                "seen",
                "arrived",
                "repeat_views",
                "views",
                "mean_us",
                "p95_us",
            ]
        )
        for seed in SEEDS:
            actors = {mode: actor_for(out / mode, seed, 100000, base, mode) for mode in WIDTH}
            for actor, _, _ in actors.values():
                ppo.episode(actor, envs["fresh"], 299999)
            for group, i, world in panel(0):
                env = envs[group]
                # Rotate the order to distribute thermal and scheduling noise.
                names = list(WIDTH)
                offset = i % len(names)
                for mode in names[offset:] + names[:offset]:
                    actor, ticks, _ = actors[mode]
                    torch.manual_seed(400000 + i)
                    timings = []
                    score, rate, secured, duration = ppo.episode(actor, env, world, timings=timings)
                    writer.writerow(
                        [
                            mode,
                            seed,
                            ticks,
                            group,
                            world,
                            400000 + i,
                            score,
                            round(rate * 3),
                            secured,
                            duration,
                            len(env.seen),
                            len(env.arrived),
                            env.observations - len(env.visits),
                            env.observations,
                            round(fmean(timings) / 1000, 3),
                            sorted(timings)[math.ceil(0.95 * len(timings)) - 1] / 1000,
                        ]
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--evaluate-only", action="store_true")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    dest = args.csv or args.out / "results.csv"
    if dest.exists():
        parser.error("choose an unused CSV path")
    if not args.evaluate_only:
        args.out.mkdir(parents=True, exist_ok=False)
        for mode in WIDTH:
            (args.out / mode).mkdir()
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            jobs = [
                pool.submit(train_seed, args.out / mode, seed, mode)
                for seed in SEEDS
                for mode in WIDTH
            ]
            for job in jobs:
                job.result()
    evaluate(args.out, dest)


if __name__ == "__main__":
    main()
