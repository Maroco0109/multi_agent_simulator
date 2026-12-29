"""LLM-06.4: check synthetic forks offline or enumerate single-tick effects on F."""

import argparse
import re
from dataclasses import replace
from datetime import UTC, datetime
from time import monotonic

from llm_carry_split import read
from llm_causal_rollout import collect
from llm_causal_split import load_panel
from llm_causal_stats import summarize
from llm_frozen import distribution, predict, world
from llm_pilot import CHECKPOINT, STEP, verify_parent
from llm_policy_gradient import PilotPolicy
from llm_rollout import TechnicalFailure
from llm_sft import TIMEOUT, TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save

from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.scenarios.cooperation import CooperationConfig, load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import parse_world

FILES = [
    "configs/experiments/llm064.json",
    "configs/cooperation.toml",
    *(f"scripts/llm_causal{s}.py" for s in ("", "_rollout", "_split", "_stats")),
    "scripts/llm_policy_gradient.py",
    "scripts/llm_pilot.py",
    "src/mas_sandbox/policies/llm_carry.py",
    "src/mas_sandbox/policies/cooperation.py",
    "src/mas_sandbox/policies/cooperation_motion.py",
    "src/mas_sandbox/core/transport.py",
    "src/mas_sandbox/core/communication.py",
    "src/mas_sandbox/runner/cooperation.py",
    "src/mas_sandbox/telemetry/cooperation_log.py",
]


def smoke():
    """No model, tokenizer, private files or run output. Exercise real transport physics."""
    spec, state = parse_world((ROOT / "configs/maps/cooperation_01.txt").read_text())
    spec = replace(spec, rules=replace(spec.rules, max_ticks=8))

    def select(prompt):
        return Choice(1 if 1 in prompt.labels else 0)

    cases = {}
    for seat in "ABC":
        row = dict(
            episode_id=f"fixture-{seat}", seat=seat, terrain="fixture", layout_hash="fixture"
        )
        args = (spec, state, CooperationConfig(), seat)
        params = (args, row, "fixture", select, len, lambda: None)
        group = collect(*params)
        if group != collect(*params):
            raise ValueError("fixture replay drift")
        cases[seat] = [
            (s["tick"], [(b["command"], b["reward"], b["blocked"]) for b in s["branches"]])
            for s in group["states"]
        ]
    if cases != {
        "A": [(3, [(d, int(d == "E"), False) for d in "NESW"])],
        "B": [(8, [(d, 0, d == "E") for d in "NESW"])],
        "C": [],
    }:
        raise ValueError("unexpected synthetic intervention outcomes")
    print("Synthetic only: single success, all failed, blocked, no opportunity and replay OK")


def checked_group(model, monitor, args, row, elapsed, errors):
    def select(prompt):
        nonlocal tokens
        monitor.sample()
        result = predict(model, prompt)
        times.append(result["seconds"])
        size = len(result["tokens"])
        tokens += size
        if not 0 < size <= TOKEN_LIMIT:
            raise TechnicalFailure("goal token budget exceeded")
        if result["seconds"] > TIMEOUT:
            raise TechnicalFailure("goal timeout")
        return Choice(result["label"], result["log_probability"])

    for attempt in (1, 2):
        times = []
        tokens = 0

        try:
            group = collect(args, row, model.version, select, model.count_tokens, monitor.sample)
        except TechnicalFailure as exc:
            errors.append(
                dict(
                    episode_id=row["episode_id"],
                    attempt=attempt,
                    reason=str(exc),
                    calls=len(times),
                    tokens=tokens,
                    seconds=sum(times),
                )
            )
            if attempt == 2:
                raise
            continue
        if model.delta() != 0:
            raise ValueError("M3 changed during collection")
        elapsed.extend(times)
        return dict(**group, goal_tokens=tokens)


def run(run_id, check):
    if not re.fullmatch(r"llm064-[a-zA-Z0-9_-]{1,48}", run_id) or run_id == "llm064-split-v1":
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing run")
    started = datetime.now(UTC).isoformat()
    monitor = TrainingMonitor(out)
    panel = load_panel()
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    version = verify_parent()
    contract = dict(
        schema="llm064.v1",
        checkpoint=CHECKPOINT,
        adapter=version,
        inputs=fingerprints(ROOT, FILES),
        bootstrap_seed=42,
        bootstrap_draws=5000,
    )
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != contract:
            raise ValueError("changed causal experiment contract")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))
    groups, errors, times = [], [], []
    try:
        monitor.sample(force=True)
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        for i, row in enumerate(panel.values(), 1):
            args = world(config, panel, row)
            group = checked_group(model, monitor, args, row, times, errors)
            path = out / f"group-{i:02d}.json"
            if check:
                if read(path) != group:
                    raise ValueError(f"causal replay mismatch at layout {i}")
            else:
                save(path, group)
            groups.append(group)
            if i == 1:
                monitor.sample(force=True)
            print(i, len(group["states"]), "intervention points", flush=True)

        model.check_base()
        result = summarize(groups)
        games = result["layouts"] + result["branches"]
        if games > 312 or len(times) > 3 * games:
            raise ValueError("causal rollout budget exceeded")
        result.update(
            games=games, goal_calls=len(times), goal_tokens=sum(g["goal_tokens"] for g in groups)
        )
        if verify_parent() != version or fingerprints(ROOT, FILES) != contract["inputs"]:
            raise ValueError("experiment inputs changed")
        monitor.sample(force=True)
        if check:
            if result != previous["result"]:
                raise ValueError("causal summary changed")
            print("Verified every F trajectory, fork and summary")
        else:
            save(
                out / "run.json",
                dict(
                    contract=contract,
                    result=result,
                    errors=errors,
                    resources=monitor.samples,
                    mlx_peak_bytes=model.mx.get_peak_memory(),
                    started=started,
                    ended=datetime.now(UTC).isoformat(),
                    seconds=monotonic() - monitor.start,
                    latency_s=distribution(times) if times else None,
                ),
            )
        print("Mixed layouts:", result["mixed_layouts"], "of", result["layouts"], result["paired"])
        print("Retries:", errors)
    except Exception as exc:
        if not check:
            save(out / "failure.json", dict(error=str(exc), errors=errors, completed=len(groups)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true", help="Model-free public fixture only")
    mode.add_argument(
        "--collect", action="store_true", help="Run the private F panel with local M3"
    )
    mode.add_argument("--check", action="store_true", help="Reload M3 and replay the full run")
    parser.add_argument("--run-id", default="llm064-v1")
    args = parser.parse_args()
    if args.smoke:
        smoke()
    else:
        run(args.run_id, args.check)
