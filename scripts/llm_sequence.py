"""LLM-06.6: offline frozen-M3 two-tick carry and intermediate reward study."""

import argparse
import re
from datetime import UTC, datetime
from time import monotonic

from llm_carry_split import read
from llm_frozen import distribution, predict, world
from llm_pilot import CHECKPOINT, STEP, verify_parent
from llm_policy_gradient import PilotPolicy
from llm_rollout import TechnicalFailure
from llm_sequence_rollout import collect
from llm_sequence_split import load_panel
from llm_sequence_stats import paths, summarize, validate
from llm_sft import TIMEOUT, TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save
from llm_timing_probe import probe

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.scenarios.cooperation import load_cooperation_config

FILES = [
    "configs/cooperation.toml",
    "configs/experiments/llm066.json",
    "configs/experiments/llm065.json",
    "configs/llm06/requirements.txt",
    "configs/llm06/qwen.json",
    *(
        f"scripts/{f}.py"
        for f in (
            "llm_sequence",
            "llm_sequence_rollout",
            "llm_sequence_split",
            "llm_sequence_stats",
            "llm_sequence_proxy",
            "llm_splits",
            "llm_rollout",
            "llm_carry_split",
            "llm_causal_split",
            "llm_timing_split",
            "llm_timing_probe",
            "llm_timing_stats",
            "llm_causal_rollout",
            "llm_causal_stats",
            "llm_carry_stats",
            "llm_debias_policy",
            "llm_frozen",
            "llm_pilot",
            "llm_policy_gradient",
            "llm_model",
            "llm_lora",
            "llm_sft",
            "llm_resources",
            "cooperation_pilot",
        )
    ),
    *(str(p.relative_to(ROOT)) for p in sorted((ROOT / "src/mas_sandbox").rglob("*.py"))),
]


def measure(model, monitor, args, row, times):
    cache = {}

    def select(prompt):
        key = (prompt.text, tuple(prompt.labels))
        if key not in cache:
            record = predict(model, prompt)
            size = len(record["tokens"])
            times["goal"].append(record["seconds"])
            times["goal_tokens"] += size
            if not 0 < size <= TOKEN_LIMIT or record["seconds"] > TIMEOUT:
                raise TechnicalFailure("goal budget exceeded")
            cache[key] = Choice(record["label"], record["log_probability"])
        return cache[key]

    group = collect(
        args,
        row,
        model.version,
        select,
        model.count_tokens,
        monitor.sample,
        lambda prompt: probe(model, prompt, times),
    )
    validate(group)
    items = list(paths(group))
    goals = sum(len(b["outcome"]["goals"]) for b in items)
    menus = sum(b["choice"] is not None for b in items)
    if (
        len(items) > 21
        or not len(cache) <= goals <= 3 * len(items)
        or not len(times["direction"]) == menus <= 5
    ):
        raise ValueError("inference budget exceeded")
    group["budget"] = dict(
        goal_choices=goals,
        goal_calls=len(cache),
        goal_tokens=times["goal_tokens"],
        direction_calls=4 * menus,
        direction_tokens=times["direction_tokens"],
    )
    if model.delta() != 0:
        raise ValueError("M3 adapter changed")
    return group


def checked_group(model, monitor, args, row, errors):
    for attempt in (1, 2):
        times = dict(goal=[], direction=[], goal_tokens=0, direction_tokens=0)
        try:
            return measure(model, monitor, args, row, times), times
        except TechnicalFailure as exc:
            errors.append(
                dict(episode_id=row["episode_id"], attempt=attempt, reason=str(exc), timings=times)
            )
            if attempt == 2:
                raise


def evaluate(model, monitor, panel, check, errors):
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    groups = []
    timings = {"goal": [], "direction": []}
    for i, row in enumerate(panel.values(), 1):
        group, times = checked_group(model, monitor, world(config, panel, row), row, errors)
        path = monitor.out / f"H-{i:02}.json"
        if check:
            if read(path) != group:
                raise ValueError(f"sequence replay changed at H-{i:02}")
        else:
            save(path, group)
        groups.append(group)
        for k in timings:
            timings[k].extend(times[k])
        if i in (1, 8, 24):
            monitor.sample(force=True)
        print(f"H-{i:02}", sum(1 for _ in paths(group)), "games", flush=True)
    result = summarize(groups)
    result["budget"] = {k: sum(g["budget"][k] for g in groups) for k in groups[0]["budget"]}
    return result, {k: distribution(v) for k, v in timings.items() if v}


def run(run_id, check):
    if not re.fullmatch(r"llm066-[a-zA-Z0-9_-]{1,48}", run_id) or run_id == "llm066-split-v1":
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, existing or missing run")
    monitor = TrainingMonitor(out)
    started = datetime.now(UTC).isoformat()
    panel = load_panel()
    version = verify_parent()
    contract = dict(
        schema="llm066.v1",
        adapter=version,
        checkpoint=CHECKPOINT,
        inputs=fingerprints(ROOT, FILES),
        bootstrap_seed=42,
        bootstrap_draws=5000,
    )
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != contract:
            raise ValueError("sequence contract changed")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))
    errors = []
    try:
        monitor.sample(force=True)
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        result, latency = evaluate(model, monitor, panel, check, errors)
        model.check_base()
        if (
            verify_parent() != version
            or fingerprints(ROOT, FILES) != contract["inputs"]
            or panel != load_panel()
        ):
            raise ValueError("sequence inputs changed")
        monitor.sample(force=True)
        if check:
            if result != previous["result"]:
                raise ValueError("sequence statistics changed")
            print("Verified H trajectories, probabilities, windows and comparisons")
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
                    latency_s=latency,
                ),
            )
        print(result["assessment"], "retries", [(e["episode_id"], e["reason"]) for e in errors])
    except Exception as exc:
        if not check:
            save(
                out / "failure.json",
                dict(error=str(exc), errors=errors, completed=len(list(out.glob("H-*.json")))),
            )
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--collect", action="store_true", help="Run M3 on fresh H under fixed settings"
    )
    mode.add_argument("--check", action="store_true", help="Reload M3 and verify all H paths")
    parser.add_argument("--run-id", default="llm066-v1")
    args = parser.parse_args()
    run(args.run_id, args.check)
