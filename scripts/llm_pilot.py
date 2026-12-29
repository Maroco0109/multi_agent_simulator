"""LLM-06: run the fixed P panel and discard one diagnostic RLOO step."""

import argparse
import json
import math
import re
from time import monotonic

from llm_model import MANIFEST, MODEL, sha256, verify_files
from llm_policy_gradient import RATE, PilotPolicy, update
from llm_rollout import TechnicalFailure, collect, diagnostics
from llm_sft import PILOT_SEED, TrainingMonitor, fingerprints, identity, read_state
from llm_splits import BASE, ROOT, load_panel, provenance, save

from mas_sandbox.scenarios.cooperation import load_cooperation_config

PARENT = BASE / "llm05-v1"
STEP = PARENT / "step-142"
CHECKPOINT = "4893a83b488b5c9661debccd8b0b33b978e538f8ed9ef6111ba7ec7cc3801637"


def verify_parent():
    verify_files(MODEL, MANIFEST["sha256"])
    training = PARENT / "training.json"
    if (
        sha256(STEP / "state.json") != CHECKPOINT
        or json.loads(training.read_text())["identity"] != identity()
    ):
        raise ValueError("unexpected SFT checkpoint or inputs")
    return read_state(STEP, sha256(training))["files"]["adapters.safetensors"]


def gate(groups, proof):
    if len(groups) != 24 or len({g["episode_id"] for g in groups}) != 24:
        raise ValueError("expected all 24 distinct P groups")
    mixed = [g for g in groups if g["kind"] == "mixed"]
    return (
        len(mixed) >= 3
        and proof is not None
        and proof["episode_id"] == mixed[0]["episode_id"]
        and proof["step"] == 1
        and all(math.isfinite(proof[k]) and proof[k] > 0 for k in ("grad_norm", "delta"))
    )


def run_group(model, monitor, config, panel, row, errors):
    for attempt in (1, 2):
        try:
            return collect(model, monitor, config, panel, row, model.version)
        except TechnicalFailure as exc:
            errors.append(dict(episode_id=row["episode_id"], attempt=attempt, error=str(exc)))
            if attempt == 2:
                raise


def main(run_id, check=False):
    if not re.fullmatch(r"llm06-[A-Za-z0-9_-]{1,58}", run_id):
        raise ValueError("invalid run ID")
    out = BASE / run_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing run")
    monitor = TrainingMonitor(out)
    version = verify_parent()
    panel = load_panel(BASE / "llm01-v1", "pilot")
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    contract = dict(
        schema="llm06.v1",
        seed=PILOT_SEED,
        learning_rate=RATE,
        checkpoint=CHECKPOINT,
        adapter=version,
        inputs=fingerprints(
            ROOT,
            [f"scripts/llm_{name}.py" for name in ("pilot", "policy_gradient", "rloo", "rollout")],
        ),
    )
    if check:
        previous = json.loads((out / "run.json").read_text())
        if contract != previous["contract"]:
            raise ValueError("pilot contract changed")
    else:
        out.mkdir()
        save(out / "source.json", dict(contract=contract, source=provenance()))
    errors = []
    groups = []
    try:
        model = PilotPolicy(STEP, version)
        model.infer("Goal:")
        monitor.sample(force=True)
        for index, row in enumerate(panel.values(), 1):
            group = run_group(model, monitor, config, panel, row, errors)
            if model.delta() != 0:
                raise ValueError("adapter changed during collection")
            path = out / f"group-{index:02d}.json"
            if check:
                if group != json.loads(path.read_text()):
                    raise ValueError(f"replay mismatch in group {index}")
            else:
                save(path, group)
            groups.append(group)
            print(index, group["kind"], [b["reward"] for b in group["branches"]], flush=True)
        model.check_base()
        summary = diagnostics(groups)
        if summary["branches"] != 96 or summary["choices"] > 288:
            raise ValueError("invalid pilot budget")
        proof = None
        for group in groups:
            if group["kind"] == "mixed" and proof is None:
                proof = update(model, group, monitor)
        if verify_parent() != version:
            raise ValueError("parent changed")
        monitor.sample(force=True)
        result = dict(summary=summary, update=proof, eligible=gate(groups, proof))
        if check:
            if result != previous["result"]:
                raise ValueError("restored pilot result changed")
            print("Verified all branches and pilot result")
        else:
            save(
                out / "run.json",
                dict(
                    contract=contract,
                    result=result,
                    errors=errors,
                    seconds=monotonic() - monitor.start,
                    resources=monitor.samples,
                    mlx_peak_bytes=model.mx.get_peak_memory(),
                ),
            )
        print(summary, "eligible", result["eligible"])
    except Exception as exc:
        if not check:
            save(out / "failure.json", dict(error=str(exc), errors=errors, completed=len(groups)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm06-v1")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    main(args.run_id, args.check)
