"""RL-08: train CPU PPO v2, verify resume and evaluate frozen policies."""

import argparse
import csv
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import ppo
import torch

from mas_sandbox.core.models import AgentStatus, TileType
from mas_sandbox.rl.environment import RaceEnv, ppo_contract
from mas_sandbox.scenarios.config import load_scenario_config

SEEDS = (11, 22, 33)
STEPS = (1000, 10000, 100000)


def load(path):
    return torch.load(path, map_location="cpu", weights_only=True)


def check_equal(a, b):
    for name in ("spec", "ticks", "episodes", "history"):
        if a[name] != b[name]:
            raise ValueError(f"Resume mismatch: {name}")
    if not torch.equal(a["rng"], b["rng"]) or any(
        not torch.equal(value, b["weights"][key]) for key, value in a["weights"].items()
    ):
        raise ValueError("Resume mismatch: actor or RNG")


def train_seed(out, seed, memory="none"):
    args = argparse.Namespace(memory=memory, seed=seed, shaped=False, device="cpu", skip_eval=True)
    previous = None
    for steps in STEPS:
        args.out = out / f"{seed}-{steps}.pt"
        args.steps = steps
        args.resume = previous is not None
        if previous is not None:
            shutil.copyfile(previous, args.out)
        ppo.train(args)
        previous = args.out
        if steps == 10000:
            args.out = out / f"{seed}-continuous.pt"
            args.resume = False
            ppo.train(args)
            check_equal(load(previous), load(args.out))
            print(seed, "resume verified", flush=True)


class ObservedRace(RaceEnv):
    """Record only observations available before an agent chooses its action."""

    def reset(self, seed):
        self.seen = set()
        self.arrived = set()
        self.visits = set()
        self.observations = 0
        return self.record(super().reset(seed))

    def record(self, views):
        for key, obs in views.items():
            self.observations += 1
            self.visits.add((key, obs.self_position()))
            if any(t.tile is TileType.EXIT for t in obs.visible_tiles):
                self.seen.add(key)
            if obs.tile_at(obs.self_position()) is TileType.EXIT:
                self.arrived.add(key)
        return views

    def step(self, actions):
        views, *rest = super().step(actions)
        return (self.record(views), *rest)


def panel(episodes):
    # ppo.train visits 100000 + episode index, starting at zero.
    n = min(30, episodes)
    for i in range(n):
        yield "train", i, 100000 + (2 * i + 1) * episodes // (2 * n)
    for i in range(30):
        yield "fresh", i, 200000 + i
        yield "rooms", i, 3000 + i


def actor_for(out, seed, steps, config, memory="none"):
    torch.manual_seed(seed)
    actor = ppo.model(memory=memory)
    if not steps:
        return actor.eval(), 0, 0
    saved = load(out / f"{seed}-{steps}.pt")
    expected = dict(
        seed=seed,
        shaped=False,
        device="cpu",
        map=config.map_sha256,
        scenario=config.to_dict(),
        contract=ppo_contract(),
    )
    if memory != "none":
        expected["memory"] = memory
    if (
        saved["spec"] != expected
        or not steps <= saved["ticks"] < steps + 4 * config.rules.max_ticks
    ):
        raise ValueError("Unexpected PPO checkpoint")
    actor.load_state_dict(saved["weights"])
    return actor.eval(), saved["ticks"], saved["episodes"]


def evaluate_seed(out, seed):
    torch.set_num_threads(1)
    config = load_scenario_config(Path("configs/resource_race.toml"))
    base = ObservedRace(config)
    rooms = ObservedRace(load_scenario_config(Path("configs/resource_race_rooms.toml")))
    rows = []
    with torch.random.fork_rng(devices=[]):
        for steps in (0, *STEPS):
            actor, ticks, episodes = actor_for(out, seed, steps, config)
            for group, index, world in panel(episodes):
                env = rooms if group == "rooms" else base
                action_seed = 400000 + index
                torch.manual_seed(action_seed)
                score, _, secured, duration = ppo.episode(actor, env, world)
                counts = Counter(a.status for a in env.state.agents)
                rows.append(
                    [
                        seed,
                        steps,
                        ticks,
                        episodes,
                        group,
                        index,
                        world,
                        action_seed,
                        score,
                        counts[AgentStatus.EXTRACTED],
                        secured,
                        duration,
                        counts[AgentStatus.EXHAUSTED],
                        counts[AgentStatus.TIMED_OUT],
                        len(env.seen),
                        len(env.arrived),
                        env.observations - len(env.visits),
                        env.observations,
                    ]
                )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--evaluate-only", action="store_true")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    dest = args.csv or args.out / "results.csv"
    if dest.exists():
        parser.error("choose an unused CSV path")
    if not args.evaluate_only:
        args.out.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(max_workers=3) as pool:
        if not args.evaluate_only:
            jobs = [pool.submit(train_seed, args.out, seed) for seed in SEEDS]
            for job in jobs:
                job.result()
        jobs = [pool.submit(evaluate_seed, args.out, seed) for seed in SEEDS]
        results = [job.result() for job in jobs]
    with dest.open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "seed",
                "target",
                "ticks",
                "episodes",
                "group",
                "index",
                "world",
                "action_seed",
                "score",
                "escaped",
                "secured",
                "duration",
                "exhausted",
                "timeout",
                "seen",
                "arrived",
                "repeat_views",
                "views",
            ]
        )
        for rows in results:
            writer.writerows(rows)


if __name__ == "__main__":
    main()
