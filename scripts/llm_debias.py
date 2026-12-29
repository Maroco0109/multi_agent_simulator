"""LLM-06.3: verify D invariance, then compare paired M3 policies on E."""

import argparse
import math
import re
from datetime import UTC, datetime
from time import monotonic

from llm_carry_rollout import SEED, trajectory
from llm_carry_split import read
from llm_debias_audit import audit
from llm_debias_policy import ARMS, DirectionPolicy, Selector
from llm_debias_split import load_panel
from llm_debias_stats import compare
from llm_frozen import distribution, world
from llm_pilot import CHECKPOINT, STEP, verify_parent
from llm_policy_gradient import RATE, update
from llm_rloo import GROUP_SIZE, advantages, objective
from llm_rollout import TechnicalFailure, classify
from llm_sft import TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save

from mas_sandbox.scenarios.cooperation import load_cooperation_config

FILES = [
    "configs/experiments/llm063.json",
    *(f"scripts/llm_debias{suffix}.py" for suffix in ("", "_audit", "_policy", "_stats", "_split")),
]


def group(model, args, row, arm, control, monitor, times):
    selector = Selector(model, arm)
    key = row["episode_id"]
    baseline, frames = control
    branches = []
    for index in range(GROUP_SIZE):
        monitor.sample()
        branch, _ = trajectory(selector, monitor, args, key, index, times, frames)
        branches.append(branch)
    rewards = [b["reward"] for b in branches]
    logs = [[d["log_probability"] for d in b["decisions"]] for b in branches]
    return dict(
        episode_id=key,
        terrain=row["terrain"],
        seat=row["seat"],
        layout_hash=row["layout_hash"],
        version=model.version,
        kind=classify(branches),
        baseline=baseline,
        branches=branches,
        advantages=list(advantages(rewards)),
        loss=objective(rewards, logs),
    )


def collect(model, monitor, args, row, times, errors):
    for attempt in (1, 2):
        try:
            control = trajectory(model, monitor, args, row["episode_id"], -1, times["rule"])
            return {arm: group(model, args, row, arm, control, monitor, times[arm]) for arm in ARMS}
        except TechnicalFailure as exc:
            errors.append(dict(episode_id=row["episode_id"], attempt=attempt, reason=str(exc)))
            if attempt == 2:
                raise


def assessment(stats, cycle, proof):
    arms = stats["arms"]
    first = next((g for g in cycle if g["kind"] == "mixed"), None)
    return dict(
        signal=arms["cycle"]["groups"]["mixed"] >= 3
        and arms["cycle"]["groups"]["mixed"] > arms["raw"]["groups"]["mixed"],
        gradient_verified=first is not None
        and proof is not None
        and proof["episode_id"] == first["episode_id"]
        and proof["step"] == 1
        and all(math.isfinite(proof[k]) and proof[k] > 0 for k in ("grad_norm", "delta")),
        delivery=all(
            stats["paired"][key]["gain_pp"] >= 5 and stats["paired"][key]["lower_pp"] > 0
            for key in ("cycle_vs_raw", "cycle_vs_uniform")
        ),
    )


def collect_panel(model, panel, monitor, out, check, errors, times):
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    panels = {arm: [] for arm in ARMS}
    for i, row in enumerate(panel.values(), 1):
        args = world(config, panel, row)
        groups = collect(model, monitor, args, row, times, errors)
        if model.delta() != 0:
            raise ValueError("adapter changed during collection")
        path = out / f"group-{i:02d}.json"
        if check:
            if read(path) != groups:
                raise ValueError(f"paired replay changed at layout {i}")
        else:
            save(path, groups)
        for arm in ARMS:
            panels[arm].append(groups[arm])
        if i == 1:
            monitor.sample(force=True)
        print(i, [groups[a]["kind"] for a in ARMS], flush=True)
    model.check_base()
    return panels


def run(run_id, check=False):
    if not re.fullmatch(r"llm063-[a-zA-Z0-9_-]{1,48}", run_id):
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing run")
    started = datetime.now(UTC).isoformat()
    monitor = TrainingMonitor(out)
    version = verify_parent()
    panel = load_panel()
    contract = dict(
        schema="llm063.v1",
        adapter=version,
        checkpoint=CHECKPOINT,
        seed=SEED,
        learning_rate=RATE,
        inputs=fingerprints(ROOT, FILES),
    )
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != contract:
            raise ValueError("changed debias contract")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))
    errors = []
    times = {a: dict(goal=[], direction=[]) for a in ("rule", *ARMS)}
    try:
        diagnostics = audit(monitor.sample)
        shift = diagnostics["cycle"]["aligned_tv_pp"]["shift"]
        if (
            shift > 0.1 * diagnostics["raw"]["aligned_tv_pp"]["shift"]
            or diagnostics["max_shift_error"] > 1e-6
        ):
            raise ValueError("cycle failed the shift invariance check")
        print("D verified", shift, diagnostics["original_tv_from_uniform_pp"], flush=True)
        monitor.sample(force=True)
        model = DirectionPolicy(STEP, version)
        model.infer("Goal:")
        panels = collect_panel(model, panel, monitor, out, check, errors, times)
        stats = compare(panels)
        first = next((g for g in panels["cycle"] if g["kind"] == "mixed"), None)
        proof = update(model, first, monitor) if first else None
        result = dict(
            audit=diagnostics,
            comparison=stats,
            update=proof,
            assessment=assessment(stats, panels["cycle"], proof),
        )
        if verify_parent() != version or fingerprints(ROOT, FILES) != contract["inputs"]:
            raise ValueError("changed experiment inputs")
        monitor.sample(force=True)
        if check:
            if result != previous["result"]:
                raise ValueError("RLOO or comparison changed after restore")
            print("Verified D, all E trajectories, comparisons and update")
        else:
            save(
                out / "run.json",
                dict(
                    contract=contract,
                    result=result,
                    errors=errors,
                    started=started,
                    ended=datetime.now(UTC).isoformat(),
                    seconds=monotonic() - monitor.start,
                    resources=monitor.samples,
                    mlx_peak_bytes=model.mx.get_peak_memory(),
                    latency_s={
                        a: {k: distribution(t) for k, t in items.items() if t}
                        for a, items in times.items()
                    },
                ),
            )
        print(result["assessment"], stats["paired"])
    except Exception as exc:
        if not check:
            save(
                out / "failure.json",
                dict(error=str(exc), errors=errors, completed=len(list(out.glob("group-*.json")))),
            )
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm063-v1")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    run(args.run_id, args.check)
