"""LLM-06.2: diagnose digit and compass preferences on paired D observations."""

import argparse
import re
from datetime import UTC, datetime
from time import monotonic

from llm_bias_grid import build_grid
from llm_bias_replay import ADAPTER, SOURCE_DIGEST, observations
from llm_bias_stats import summarize
from llm_carry_split import read
from llm_frozen import distribution, predict
from llm_model import FrozenModel, sha256
from llm_pilot import STEP, verify_parent
from llm_policy_gradient import PilotPolicy
from llm_resources import guard, snapshot
from llm_rloo import sample
from llm_sft import TrainingMonitor, fingerprints, release
from llm_splits import BASE, ROOT, provenance, save

from mas_sandbox.policies.llm_scores import check_reload, score
from mas_sandbox.telemetry.cooperation_log import digest

MODELS = ("M3", "M1")
FILES = [f"scripts/llm_bias{name}.py" for name in ("", "_grid", "_stats", "_replay")]


def verdict(primary):
    gap = primary["digit_minus_east"]
    if primary["digit_1"]["lower_pp"] > 0 and gap["lower_pp"] > 0:
        return "digit_1"
    if primary["east"]["lower_pp"] > 0 and gap["upper_pp"] < 0:
        return "east"
    return "inconclusive"


def analyze(name, rows, prompts, grids, records):
    if prompts.keys() != records.keys():
        raise ValueError("incomplete prediction set")
    probabilities = {}
    for key, prompt in prompts.items():
        record = records[key]
        if record["prompt_hash"] != key or list(prompt.labels) != record["labels"]:
            raise ValueError("prompt or allowed mask mismatch")
        probabilities[key] = score(record["logits"], prompt.labels).probabilities
    cases = []
    drift = 0.0
    for row in rows:
        decision = row["decision"]
        key = decision["prompt_hash"]
        labels = decision["labels"]
        if name == "M3":
            rec = records[key]
            drift = max(drift, check_reload(decision["logits"], rec["logits"], labels))
            action = sample(rec["logits"], labels, decision["draw"])[0]
            if rec["tokens"] != decision["tokens"] or action != decision["label"]:
                raise ValueError("changed identity tokens or sampled direction")
        cases.append(
            dict(
                episode_id=row["episode_id"],
                branch=row["branch"],
                tick=row["tick"],
                labels=labels,
                cells=[
                    dict(rotation=r, shift=s, order=o, probabilities=probabilities[h])
                    for (r, s, o), h in grids[key].items()
                ],
            )
        )
    result = summarize(cases)
    result.update(verdict=verdict(result["primary"]), source_drift=drift if name == "M3" else None)
    return result


def load_model(name):
    return PilotPolicy(STEP, ADAPTER) if name == "M3" else FrozenModel()


def verify_sample(name, prompts, grids, records, monitor):
    # Cover every identity and an intervention per original input on a fresh load.
    keys = sorted({grid[cell] for grid in grids.values() for cell in ((0, 0, 0), (1, 2, 1))})
    monitor.sample(force=True)
    model = load_model(name)
    drift = 0.0
    for key in keys:
        monitor.sample()
        tokens, logits = model.infer(prompts[key].text)
        if tokens != records[key]["tokens"]:
            raise ValueError("reload changed token IDs")
        drift = max(drift, check_reload(records[key]["logits"], logits, prompts[key].labels))
    mx = model.mx
    del model
    release(mx)
    return dict(count=len(keys), max_error=drift)


def measure(name, prompts, monitor):
    monitor.sample(force=True)
    model = load_model(name)
    model.infer("Goal:")
    records = {}
    times = []
    for key, prompt in prompts.items():
        monitor.sample()
        prediction = predict(model, prompt)
        times.append(prediction["seconds"])
        records[key] = {k: prediction[k] for k in ("tokens", "logits", "labels", "prompt_hash")}
        if len(records) in (1, 8):
            monitor.sample(force=True)
    if name == "M3":
        model.check_base()
        if model.delta() != 0:
            raise ValueError("M3 changed during inference")
    mx = model.mx
    del model
    release(mx)
    return records, dict(
        latency_s=distribution(times),
        warmup=1,
        tokens=sum(len(r["tokens"]) for r in records.values()),
        mlx_peak_bytes=mx.get_peak_memory(),
    )


def dataset(tick):
    rows = observations(tick)
    prompts, grids = build_grid(rows)
    if len(grids) != 42 or len(prompts) > 42 * 64 or len({r["episode_id"] for r in rows}) != 17:
        raise ValueError("unexpected observation coverage")
    return rows, prompts, grids


def main(run_id, check=False, prepare=False):
    if not re.fullmatch(r"llm062-[A-Za-z0-9_-]{1,48}", run_id):
        raise ValueError("invalid run id")
    out = BASE / run_id
    if out.resolve() != out.absolute() or (not prepare and out.exists() != check):
        raise ValueError("linked, missing or existing run")
    started = datetime.now(UTC).isoformat()
    if prepare or check:
        # CPU-only replay. Enforce the same pressure and swap ceilings without loading MLX.
        start = last = monotonic()
        first = snapshot(ROOT)
        guard(first, first, 0, 0)

        def tick():
            nonlocal last
            if monotonic() - last >= 5:
                guard(first, snapshot(ROOT), monotonic() - start, 0)
                last = monotonic()
    else:
        monitor = TrainingMonitor(out)
        tick = monitor.sample
    rows, prompts, grids = dataset(tick)
    coverage = dict(
        layouts=len({row["episode_id"] for row in rows}),
        cases=len(rows),
        originals=len(grids),
        prompts=len(prompts),
        cells=sum(len(grids[r["decision"]["prompt_hash"]]) for r in rows),
    )
    print("Replayed D", coverage, flush=True)
    if prepare:
        return
    contract = dict(
        schema="llm062.v1",
        source=SOURCE_DIGEST,
        adapter=ADAPTER,
        inputs=fingerprints(ROOT, FILES),
        grid=digest(sorted(prompts)),
        coverage=coverage,
        bootstrap_seed=42,
        bootstrap_draws=5000,
    )
    if check:
        previous = read(out / "run.json")
        if previous["contract"] != contract:
            raise ValueError("changed bias contract")
    else:
        if verify_parent() != ADAPTER:
            raise ValueError("wrong checkpoint")
        out.mkdir(mode=0o700)
        save(out / "source.json", dict(contract=contract, started=started, source=provenance()))
    results = {}
    metrics = {}
    for name in MODELS:
        path = out / f"{name}.json"
        if check:
            if sha256(path) != previous["metrics"][name]["sha256"]:
                raise ValueError("changed model outputs")
            records = read(path)
        else:
            records, metrics[name] = measure(name, prompts, monitor)
            save(path, records)
            metrics[name]["sha256"] = sha256(path)
            metrics[name]["reload"] = verify_sample(name, prompts, grids, records, monitor)
        results[name] = analyze(name, rows, prompts, grids, records)
        print(name, results[name]["verdict"], results[name]["primary"], flush=True)
        tick()
    if check:
        if results != previous["results"]:
            raise ValueError("analysis changed")
        print("Verified both models from saved logits")
    else:
        if verify_parent() != ADAPTER or fingerprints(ROOT, FILES) != contract["inputs"]:
            raise ValueError("experiment inputs changed")
        monitor.sample(force=True)
        save(
            out / "run.json",
            dict(
                contract=contract,
                results=results,
                metrics=metrics,
                resources=monitor.samples,
                seconds=monotonic() - monitor.start,
                started=started,
                ended=datetime.now(UTC).isoformat(),
            ),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm062-v1")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true", help="check D replay and grid only")
    mode.add_argument("--check", action="store_true", help="recompute from local saved logits")
    args = parser.parse_args()
    main(args.run_id, args.check, args.prepare)
