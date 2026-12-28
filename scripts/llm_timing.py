"""LLM-06.5: diagnose F, then evaluate a fixed stopping policy on fresh G layouts."""

import argparse
import re
from datetime import UTC, datetime
from time import monotonic

import llm_causal as causal
import llm_causal_split as prior
import llm_timing_split as fresh
from llm_carry_split import read
from llm_frozen import distribution, world
from llm_pilot import CHECKPOINT, STEP, verify_parent
from llm_policy_gradient import PilotPolicy
from llm_sft import TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save
from llm_timing_probe import checked_group
from llm_timing_stats import summarize

from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.telemetry.cooperation_log import digest

SOURCE = BASE / "llm064-v1"
REFERENCE = "08bf5eed2943a774864377ad0bd82ed833c2984048a25f0fdd3b2c8470f04e67"
FILES = [
    *causal.FILES,
    "scripts/llm_debias_policy.py",
    "configs/experiments/llm065.json",
    *(f"scripts/llm_timing{s}.py" for s in ("", "_split", "_stats", "_probe", "_observations")),
]


def references(version):
    names = [f"group-{i:02}.json" for i in range(1, 25)]
    source = read(SOURCE / "run.json")
    if digest(fingerprints(SOURCE, names)) != REFERENCE or source["contract"] != dict(
        schema="llm064.v1",
        checkpoint=CHECKPOINT,
        adapter=version,
        inputs=fingerprints(ROOT, causal.FILES),
        bootstrap_seed=42,
        bootstrap_draws=5000,
    ):
        raise ValueError("F source groups or inputs changed")
    return {g["episode_id"]: g for g in (read(SOURCE / name) for name in names)}


def panels():
    f, g = prior.load_panel(), fresh.load_panel()
    for field in prior.IDENTITIES:
        if {r[field] for r in f.values()} & {r[field] for r in g.values()}:
            raise ValueError("overlapping F and G")
    return {"F": f, "G": g}


def evaluate(model, monitor, config, panel, name, sources, check, errors):
    groups, timings = [], []
    for i, row in enumerate(panel.values(), 1):
        args = world(config, panel, row)
        reference = sources[row["episode_id"]] if name == "F" else None
        group, times = checked_group(model, monitor, args, row, reference, errors)
        path = monitor.out / f"{name}-{i:02}.json"
        if check:
            if read(path) != group:
                raise ValueError(f"replay changed at {name}-{i:02}")
        else:
            save(path, group)
        groups.append(group)
        timings.append(times)
        if i == 1:
            monitor.sample(force=True)
        print(name, i, len(group["states"]), "opportunities", flush=True)

    report = summarize(groups, name)
    games = sum(1 + sum(len(s["branches"]) for s in g["states"]) for g in groups)
    latency = {k: [x for t in timings for x in t[k]] for k in ("goal", "direction")}
    if (
        games > 312
        or len(latency["goal"]) > games * 3
        or len(latency["direction"]) != report["states"]
        or report["states"] > 72
    ):
        raise ValueError("invalid inference count")
    report["budget"] = dict(
        games=games,
        baseline_replays=len(groups),
        goal_calls=len(latency["goal"]),
        direction_calls=4 * len(latency["direction"]),
        goal_tokens=sum(t["goal_tokens"] for t in timings),
        direction_tokens=sum(t["direction_tokens"] for t in timings),
    )
    return report, {k: distribution(v) for k, v in latency.items() if v}


def run(run_id, check):
    if not re.fullmatch(r"llm065-[a-zA-Z0-9_-]{1,48}", run_id) or run_id == "llm065-split-v1":
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing run")
    started = datetime.now(UTC).isoformat()
    monitor = TrainingMonitor(out)
    data = panels()
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    version = verify_parent()
    sources = references(version)
    contract = dict(
        schema="llm065.v1",
        adapter=version,
        checkpoint=CHECKPOINT,
        inputs=fingerprints(ROOT, FILES),
        reference=REFERENCE,
        bootstrap_seed=42,
        bootstrap_draws=5000,
    )
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != contract:
            raise ValueError("changed timing contract")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))
    errors, reports, latencies = [], {}, {}
    try:
        monitor.sample(force=True)
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        for name, panel in data.items():
            reports[name], latencies[name] = evaluate(
                model, monitor, config, panel, name, sources, check, errors
            )
            monitor.sample(force=True)
        model.check_base()
        if (
            verify_parent() != version
            or fingerprints(ROOT, FILES) != contract["inputs"]
            or references(version) != sources
            or panels() != data
        ):
            raise ValueError("experiment inputs changed")
        monitor.sample(force=True)
        if check:
            if reports != previous["result"]:
                raise ValueError("timing summary changed")
            print("Verified F and G trajectories, probabilities and timing comparisons")
        else:
            save(
                out / "run.json",
                dict(
                    contract=contract,
                    result=reports,
                    errors=errors,
                    started=started,
                    ended=datetime.now(UTC).isoformat(),
                    seconds=monotonic() - monitor.start,
                    resources=monitor.samples,
                    mlx_peak_bytes=model.mx.get_peak_memory(),
                    latency_s=latencies,
                ),
            )
        print("G", reports["G"]["assessment"], "retries", len(errors))
    except Exception as exc:
        if not check:
            save(
                out / "failure.json",
                dict(error=str(exc), errors=errors, completed=len(list(out.glob("[FG]-*.json")))),
            )
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--collect", action="store_true", help="Run M3 on F and G with frozen settings"
    )
    mode.add_argument("--check", action="store_true", help="Reload M3 and replay all results")
    parser.add_argument("--run-id", default="llm065-v1")
    args = parser.parse_args()
    run(args.run_id, args.check)
