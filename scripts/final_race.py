"""RL-11 frozen race panel. No model updates or selection on this panel."""

import argparse
import hashlib
import json
from pathlib import Path

import benchmark

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.rl.environment import ACTIONS, RaceEnv
from mas_sandbox.rl.evolution import config
from mas_sandbox.scenarios.resource_race import generate_world

ROOT = Path("runs")
CONFIGS = {
    name: config(suffix) for name, suffix in (("base", ""), ("loop", "_loop"), ("fork", "_fork"))
}
CASES = [(name, 610000 + 100 * i + j) for i, name in enumerate(CONFIGS) for j in range(15)]
MODES = ("none", "seen", "offset", "visits", "none_conditional", "visits_conditional")
SEEDS = (11, 22, 33)


def jobs():
    return [*benchmark.strategies(ROOT), *((m, s, "v2", {}) for m in MODES for s in SEEDS)]


def manifest():
    paths = [ROOT / f"adv04/100k/shaped-{s}.pt" for s in SEEDS]
    paths.extend(ROOT / f"rl09-study/{m}/{s}-100000.pt" for m in MODES[:4] for s in SEEDS)
    worlds = {}
    for name, seed in CASES:
        spec, state = generate_world(CONFIGS[name], seed)
        worlds[str(seed)] = [name, state_checksum(static_hash(spec), state)]
    return dict(
        worlds=worlds,
        methods=jobs(),
        maps={k: v.map_sha256 for k, v in CONFIGS.items()},
        scenarios={k: v.to_dict() for k, v in CONFIGS.items()},
        checkpoints={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        actions=[a.to_dict() for a in ACTIONS],
    )


def run_old(job, cases, out):
    method, train, policy, params = job
    choose = None
    if policy == "ppo":
        import torch

        torch.set_num_threads(1)
        choose = benchmark.actor(ROOT / f"adv04/100k/shaped-{train}.pt", train)
    with (out / f"{method}-{train}.jsonl").open("x") as f:
        for name, seed in cases:
            metrics, trace = benchmark.play(
                name, seed, policy, params, choose, env=RaceEnv(CONFIGS[name])
            )
            steps = [
                [{k: ACTIONS.index(a) for k, a in moves.items()}, points, t]
                for moves, points, t in trace
            ]
            print(json.dumps([[method, train, name, seed, steps], metrics, []]), file=f, flush=True)


def run_job(args):
    job, out = args
    method, train, policy, _ = job
    if policy != "v2":
        return run_old(job, CASES, out)
    import ppo
    import torch
    from hybrid_study import HybridRace, Mode
    from ppo_study import actor_for

    torch.set_num_threads(1)
    memory = method.removesuffix("_conditional")
    mode = Mode.PURE if method == memory else Mode.CONDITIONAL
    net = actor_for(ROOT / "rl09-study" / memory, train, 100000, CONFIGS["base"], memory)[0]
    with (out / f"{method}-{train}.jsonl").open("x") as f:
        for name, seed in CASES:
            env = HybridRace(CONFIGS[name], mode)
            torch.manual_seed(seed)
            score, _, _, _ = ppo.episode(net, env, seed)
            metrics = dict(
                score=score,
                ticks=len(env.trace),
                seconds=env.trace[-1][2],
                calls=0,
                errors=0,
                inputs=0,
                outputs=0,
            )
            print(
                json.dumps([[method, train, name, seed, env.trace], metrics, env.changes]), file=f
            )


def main():
    from concurrent.futures import ProcessPoolExecutor

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--stage", choices=("freeze", "goal", "cpu", "verify"), required=True)
    args = parser.parse_args()
    path = args.out / "manifest.json"
    frozen = json.dumps(manifest(), indent=2)
    if args.stage == "freeze":
        args.out.mkdir(parents=True, exist_ok=False)
        path.write_text(frozen)
        return
    if path.read_text() != frozen:
        raise ValueError("Frozen panel or weights changed")
    if args.stage == "verify":
        from final_scores import verify

        verify(args.out)
    elif args.stage == "goal":
        run_job((next(j for j in jobs() if j[0] == "goal"), args.out))
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(run_job, [(j, args.out) for j in jobs() if j[0] != "goal"]))


if __name__ == "__main__":
    main()
