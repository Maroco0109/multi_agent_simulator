"""LLM-06.1: compare M3 rule transport with sampled joint directions on D only."""

import argparse
import json
import re
from datetime import UTC, datetime
from time import monotonic

from llm_carry_rollout import SEED, collect
from llm_carry_split import load_panel
from llm_carry_stats import summarize
from llm_frozen import distribution
from llm_pilot import CHECKPOINT, STEP, gate, verify_parent
from llm_policy_gradient import RATE, PilotPolicy, update
from llm_rollout import TechnicalFailure
from llm_sft import TrainingMonitor, fingerprints
from llm_splits import BASE, ROOT, provenance, save

from mas_sandbox.scenarios.cooperation import load_cooperation_config

INPUTS = (
    "configs/experiments/llm061.json",
    "src/mas_sandbox/policies/llm_carry.py",
    *(
        f"scripts/llm_{name}.py"
        for name in (
            "carry_pilot",
            "carry_rollout",
            "carry_split",
            "carry_stats",
            "pilot",
            "policy_gradient",
            "rloo",
            "rollout",
        )
    ),
)


def checked_group(model, monitor, config, panel, row, timings, errors):
    for attempt in (1, 2):
        try:
            group = collect(model, monitor, config, panel, row, timings)
        except TechnicalFailure as exc:
            errors.append(dict(episode_id=row["episode_id"], attempt=attempt, reason=str(exc)))
            if attempt == 2:
                raise
            continue
        if model.delta() != 0:
            raise ValueError("M3 changed during collection")
        for b in [group["baseline"], *group["branches"]]:
            if len(b["goals"]) > 3 or len(b["decisions"]) > 3:
                raise ValueError("decision budget exceeded")
        return group


def analyze(groups, model, monitor):
    summary = summarize(groups)
    first = next((g for g in groups if g["kind"] == "mixed"), None)
    proof = update(model, first, monitor) if first else None
    return dict(
        summary=summary,
        update=proof,
        signal=gate(groups, proof) and summary["changed_and_moved"] > 0,
    )


def main(run_id, check=False):
    if not re.fullmatch(r"llm061-pilot-[A-Za-z0-9_-]{1,48}", run_id):
        raise ValueError("invalid run id")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing run")
    started = datetime.now(UTC).isoformat()
    monitor = TrainingMonitor(out)
    panel = load_panel()
    version = verify_parent()
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    contract = dict(
        schema="llm061.v1",
        seed=SEED,
        learning_rate=RATE,
        checkpoint=CHECKPOINT,
        adapter=version,
        inputs=fingerprints(ROOT, INPUTS),
    )
    if check:
        previous = json.loads((out / "run.json").read_text())
        if previous["contract"] != contract:
            raise ValueError("changed carry contract")
    else:
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))

    errors, groups = [], []
    timings = dict(goal=[], direction=[])
    try:
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        for index, row in enumerate(panel.values(), 1):
            group = checked_group(model, monitor, config, panel, row, timings, errors)
            if index == 1:
                monitor.sample(force=True)
            path = out / f"group-{index:02d}.json"
            if check:
                if json.loads(path.read_text()) != group:
                    raise ValueError(f"changed replay at group {index}")
            else:
                save(path, group)
            groups.append(group)
            print(
                index,
                group["kind"],
                group["baseline"]["reward"],
                [b["reward"] for b in group["branches"]],
                flush=True,
            )
        model.check_base()
        result = analyze(groups, model, monitor)
        if verify_parent() != version or fingerprints(ROOT, INPUTS) != contract["inputs"]:
            raise ValueError("source changed during experiment")
        monitor.sample(force=True)
        if check:
            if result != previous["result"]:
                raise ValueError("restored carry statistics or gradients changed")
            print("Verified all paired trajectories and result")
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
                        key: distribution(values) if values else None
                        for key, values in timings.items()
                    },
                ),
            )
        print(result["summary"], "signal", result["signal"])
    except Exception as exc:
        if not check:
            save(out / "failure.json", dict(completed=len(groups), errors=errors, error=str(exc)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm061-pilot-v1")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    main(args.run_id, args.check)
