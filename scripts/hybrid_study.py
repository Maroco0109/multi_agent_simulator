"""RL-10: fixed PPO proposals, observed-map overrides, and a Planner reference."""

import argparse
import csv
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

import ppo
import torch
from ppo_study import SEEDS, ObservedRace, actor_for, panel

from mas_sandbox.core.models import AgentStatus
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies.planner import PlannerPolicy
from mas_sandbox.rl.environment import ACTIONS
from mas_sandbox.rl.hybrid import Mode, ReturnRule
from mas_sandbox.scenarios.config import load_scenario_config

COLUMNS = (
    "model,seed,mode,group,world,action_seed,score,escaped,secured,exhausted,timeout,"
    "seen,arrived,ticks,decisions,triggered,overrides"
).split(",")


class HybridRace(ObservedRace):
    def __init__(self, config, mode):
        super().__init__(config)
        self.mode = mode

    def reset(self, seed):
        self.views = super().reset(seed)
        self.rules = {key: ReturnRule(self.mode) for key in self.views}
        self.changes = []
        self.trace = []
        self.triggered = 0
        self.start = perf_counter()
        return self.views

    def step(self, actions):
        applied = {}
        for key, proposal in actions.items():
            obs = self.views[key]
            action, reason = self.rules[key].decide(obs, proposal)
            self.triggered += reason is not None
            if action != proposal:
                self.changes.append(
                    [obs.tick, key, reason, ACTIONS.index(proposal), ACTIONS.index(action)]
                )
            applied[key] = action
        result = super().step(applied)
        self.views = result[0]
        self.trace.append(
            [
                {k: ACTIONS.index(a) for k, a in applied.items()},
                sum(result[-1].values()),
                perf_counter() - self.start,
            ]
        )
        return result


def planner(env, world):
    views = env.reset(world)
    agents = {k: PlannerPolicy() for k in views}
    for k, agent in agents.items():
        agent.reset(agent_id=k, seed=derive_seed(world, "policy", k))
    while views:
        views, *_ = env.step({k: agents[k].decide(obs).action for k, obs in views.items()})


def run(job):
    out, root, name, seed = job
    torch.set_num_threads(1)
    configs = {
        "fresh": load_scenario_config(Path("configs/resource_race.toml")),
        "rooms": load_scenario_config(Path("configs/resource_race_rooms.toml")),
    }
    net = (
        None
        if name == "planner"
        else actor_for(root / name, seed, 100000, configs["fresh"], name)[0]
    )
    rows = []
    with (out / f"{name}-{seed}.jsonl").open("x") as f:
        for group, i, world in panel(0):
            for mode in (Mode.PURE,) if net is None else Mode:
                env = HybridRace(configs[group], mode)
                if net is None:
                    planner(env, world)
                else:
                    torch.manual_seed(400000 + i)
                    ppo.episode(net, env, world)
                agents = env.state.agents
                winners = [a for a in agents if a.status is AgentStatus.EXTRACTED]
                row = [
                    name,
                    seed,
                    mode,
                    group,
                    world,
                    400000 + i if net is not None else "",
                    sum(s[1] for s in env.trace),
                    len(winners),
                    sum(a.inventory for a in winners),
                    sum(a.status is AgentStatus.EXHAUSTED for a in agents),
                    sum(a.status is AgentStatus.TIMED_OUT for a in agents),
                    len(env.seen),
                    len(env.arrived),
                    len(env.trace),
                    env.observations,
                    env.triggered,
                    len(env.changes),
                ]
                rows.append(row)
                print(
                    json.dumps(
                        dict(
                            row=dict(zip(COLUMNS, row, strict=True)),
                            changes=env.changes,
                            steps=env.trace,
                        ),
                        separators=(",", ":"),
                    ),
                    file=f,
                )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--models", type=Path, default=Path("runs/rl09-study"))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    jobs = [(args.out, args.models, n, s) for n in ("none", "visits") for s in SEEDS]
    jobs.append((args.out, args.models, "planner", 0))
    with (
        ProcessPoolExecutor(max_workers=args.workers) as pool,
        (args.out / "results.csv").open("x") as f,
    ):
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(COLUMNS)
        for rows in pool.map(run, jobs):
            writer.writerows(rows)


if __name__ == "__main__":
    main()
