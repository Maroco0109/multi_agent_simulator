"""Frozen ADV-08 inference benchmark. Use the isolated ADV-04 Torch environment."""

import argparse
import csv
import hashlib
import json
import math
import time
from pathlib import Path

from mas_sandbox.core.models import AgentStatus
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies import make_policy
from mas_sandbox.rl.benchmark_report import CASES, METHODS, TRAINED
from mas_sandbox.rl.environment import ACTIONS, RaceEnv, action_mask
from mas_sandbox.rl.evolution import DOMAINS, NAMES, POLICY, config
from mas_sandbox.scenarios.resource_race import score

MODEL = "exaone3.5:7.8b"


def strategies(root):
    evolution = json.loads((root / "adv05/validation.json").read_text())
    frozen = json.loads((root / "adv07/frozen.json").read_text())
    for name in ("planner", "greedy", "utility"):
        yield name, 0, name, {}
    yield "fm", 0, POLICY, {}
    for seed in (11, 22, 33):
        for name, genes in (
            ("evolution", evolution[f"{seed}-evolution"]["genes"]),
            ("failure", evolution[f"{seed}-failure"]["genes"]),
            ("revision", frozen[f"llm-{seed}"]),
            ("search", frozen[f"random-{seed}"]),
        ):
            if not all(type(g) is int and g in d for g, d in zip(genes, DOMAINS, strict=True)):
                raise ValueError("invalid saved parameters")
            yield name, seed, POLICY, dict(zip(NAMES, genes, strict=True))
        yield "ppo", seed, "ppo", {}
    yield "goal", 0, "llm", dict(mode="goal", model=MODEL, budget=2)


def actor(path, seed):
    import torch
    from ppo import distribution, encode, model

    saved = torch.load(path, map_location="cpu", weights_only=True)
    spec = saved["spec"]
    if (
        spec["seed"] != seed
        or not spec["shaped"]
        or saved["ticks"] < 100000
        or spec["map"] != config("").map_sha256
    ):
        raise ValueError(f"unexpected checkpoint {path}")
    net = model()
    net.load_state_dict(saved["weights"])
    net.eval()

    @torch.no_grad()
    def choose(views):
        x = torch.tensor([encode(v) for v in views.values()])
        mask = torch.tensor([action_mask(v) for v in views.values()])
        dist, _ = distribution(net, x, mask)
        return dict(zip(views, [ACTIONS[i] for i in dist.sample().tolist()], strict=True))

    return choose


def play(scenario, seed, policy, params, choose=None):
    env = RaceEnv(config("_" + scenario))
    views = env.reset(seed)
    agents = {}
    if choose is None:
        for key in views:
            agents[key] = make_policy(policy, params)
            agents[key].reset(agent_id=key, seed=derive_seed(seed, "policy", key))
    else:
        import torch

        torch.manual_seed(seed)
    trajectory = []
    calls = errors = inputs = outputs = 0
    start = time.perf_counter()
    while views:
        if choose is None:
            actions = {}
            for key, obs in views.items():
                decision = agents[key].decide(obs)
                actions[key] = decision.action
                meta = decision.metadata
                calls += meta.get("llm_calls", 0)
                errors += meta.get("llm_error") not in (None, "budget")
                inputs += meta.get("input_tokens", 0)
                outputs += meta.get("output_tokens", 0)
        else:
            actions = choose(views)
        if any(a not in views[k].legal_actions for k, a in actions.items()):
            raise ValueError("illegal policy action")
        views, _, _, _, scores = env.step(actions)
        trajectory.append((actions, sum(scores.values()), time.perf_counter() - start))
    result = metrics(trajectory)
    if result["score"] != sum(score(a, env.config.score) for a in env.state.agents):
        raise ValueError("inconsistent team score")
    result.update(
        escaped=sum(a.status is AgentStatus.EXTRACTED for a in env.state.agents),
        calls=calls,
        errors=errors,
        inputs=inputs,
        outputs=outputs,
    )
    return result, trajectory


def metrics(trajectory):
    return dict(
        score=sum(v for _, v, _ in trajectory),
        ticks=len(trajectory),
        seconds=trajectory[-1][2],
        step_score=sum(v for _, v, _ in trajectory[:100]),
        time_score=sum(v for _, v, t in trajectory if t <= 0.1),
    )


def verify_episode(row, trace):
    method, train, scenario, seed, steps = trace
    if (method, train, scenario, seed) != (
        row["method"],
        int(row["train"]),
        row["scenario"],
        int(row["seed"]),
    ):
        raise ValueError("misaligned trace")
    env = RaceEnv(config("_" + scenario))
    views = env.reset(seed)
    previous = 0
    for moves, points, elapsed in steps:
        if not math.isfinite(elapsed) or elapsed < previous:
            raise ValueError("invalid step time")
        previous = elapsed
        if set(moves) != set(views) or any(
            type(i) is not int
            or not 0 <= i < len(ACTIONS)
            or ACTIONS[i] not in views[k].legal_actions
            for k, i in moves.items()
        ):
            raise ValueError("invalid replay action")
        views, _, _, _, scores = env.step({k: ACTIONS[i] for k, i in moves.items()})
        if sum(scores.values()) != points:
            raise ValueError("step score mismatch")
    if views:
        raise ValueError("incomplete episode")
    actual = metrics(steps)
    actual["escaped"] = sum(a.status is AgentStatus.EXTRACTED for a in env.state.agents)
    if any(float(row[k]) != v for k, v in actual.items()):
        raise ValueError("episode mismatch")


def verify(out):
    manifest = json.loads((out / "manifest.json").read_text())
    for scenario in ("loop", "fork"):
        if config("_" + scenario).map_sha256 != manifest["maps"][scenario]:
            raise ValueError("changed map")
    expected = {
        (m, t, s, n)
        for m in METHODS
        for t in ((11, 22, 33) if m in TRAINED else (0,))
        for s, n in CASES
    }
    with (out / "scores.csv").open() as file, (out / "actions.jsonl").open() as log:
        for row, line in zip(csv.DictReader(file), log, strict=True):
            trace = json.loads(line)
            key = tuple(trace[:4])
            if key not in expected:
                raise ValueError("unexpected episode")
            expected.remove(key)
            verify_episode(row, trace)
    if expected:
        raise ValueError("missing episodes")
    print("All benchmark trajectories verified")


def run(out, root):
    import torch

    torch.set_num_threads(1)
    methods = list(strategies(root))
    paths = {s: root / f"adv04/100k/shaped-{s}.pt" for s in (11, 22, 33)}
    actors = {s: actor(p, s) for s, p in paths.items()}
    manifest = dict(
        methods=methods,
        torch=torch.__version__,
        checkpoints={s: hashlib.sha256(p.read_bytes()).hexdigest() for s, p in paths.items()},
        maps={m: config("_" + m).map_sha256 for m in ("loop", "fork")},
    )
    out.mkdir(parents=True, exist_ok=False)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    with (
        (out / "scores.csv").open("x", newline="") as file,
        (out / "actions.jsonl").open("x") as log,
    ):
        writer = None
        for method, train, policy, params in methods:
            print(method, train, flush=True)
            for scenario, seed in CASES:
                fn = actors[train] if method == "ppo" else None
                result, trace = play(scenario, seed, policy, params, fn)
                row = dict(method=method, train=train, scenario=scenario, seed=seed, **result)
                if writer is None:
                    writer = csv.DictWriter(file, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                file.flush()
                steps = [
                    ({k: ACTIONS.index(a) for k, a in moves.items()}, v, t) for moves, v, t in trace
                ]
                print(json.dumps([method, train, scenario, seed, steps]), file=log, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--root", type=Path, default=Path("runs"))
    parser.add_argument("--verify", action="store_true", help="Replay saved actions offline")
    args = parser.parse_args()
    if args.verify:
        verify(args.out)
    else:
        run(args.out, args.root)
