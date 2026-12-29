"""LLM-03: offline 1/8/24 frozen-policy pilot. Only approved P layouts are admitted."""

import argparse
import gc
import json
import re
from collections import Counter
from dataclasses import asdict
from time import monotonic, perf_counter

from cooperation_pilot import ROOT, percentile
from llm_model import (
    CACHE_LIMIT,
    CONFIG,
    MANIFEST,
    MODEL,
    FrozenModel,
    sha256,
    verify_files,
    versions,
)
from llm_resources import guard, snapshot
from llm_splits import BASE, PUBLIC, load_panel, provenance, require_member, save

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.policies.llm_prompt import GOALS
from mas_sandbox.policies.llm_scores import check_reload, score
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_log import digest, event


def distribution(values):
    if not values:
        raise ValueError("no measurements")
    return dict(n=len(values), p50=percentile(values, 0.5), p95=percentile(values, 0.95))


class Monitor:
    def __init__(self, out):
        self.out = out
        self.start = self.last = monotonic()
        self.samples = []
        self.sample(force=True)

    def sample(self, force=False):
        now = monotonic()
        if not force and now - self.last < 5:
            return
        current = snapshot(ROOT)
        size = sum(p.stat().st_size for p in self.out.glob("*") if p.is_file())
        self.samples.append(dict(seconds=now - self.start, **current))
        try:
            guard(self.samples[0], current, now - self.start, size)
        except RuntimeError as error:
            error.add_note(f"initial={self.samples[0]}, current={current}")
            raise
        if not current["model_ready"]:
            raise RuntimeError("model unavailable: check memory, disk and resident Ollama models")
        self.last = now


def world(config, panel, row):
    spec, state = generate_world(config, row["seed"], row["terrain"])
    require_member(panel, row, spec, state)
    return spec, state, config, row["seat"]


def predict(model, prompt):
    start = perf_counter()
    tokens, logits = model.infer(prompt.text)
    result = score(logits, prompt.labels)
    return dict(
        seconds=perf_counter() - start,
        prompt_hash=digest(prompt.text),
        tokens=tokens,
        logits=logits,
        labels=list(prompt.labels),
        label=result.label,
        probabilities=list(result.probabilities),
        log_probability=result.log_probability,
    )


def probes(config, panel, model, monitor):
    """Use the first eight eligible B observations, in panel and tick order."""
    prompts = []
    for row in panel.values():
        monitor.sample()
        _, agent = simulate(*world(config, panel, row), None, count_tokens=model.count_tokens)
        for op in agent.opportunities:
            if op.prompt is None:
                raise ValueError("probe overflow")
            prompts.append(op.prompt)
            if len(prompts) == 8:
                return prompts
    raise ValueError("insufficient pilot observations")


def benchmark(prompts, model, monitor):
    results = {}
    for n in (1, 8):
        monitor.sample(force=True)
        warm = predict(model, prompts[0])
        measured = [predict(model, prompt) for prompt in prompts[:n]]
        results[str(n)] = dict(
            warmup_s=warm["seconds"],
            latency_s=distribution([d["seconds"] for d in measured]),
            decisions=measured,
        )
    return results


def episode(config, panel, row, model, monitor):
    decisions = []
    args = world(config, panel, row)

    def select(prompt):
        monitor.sample()
        d = predict(model, prompt)
        decisions.append(d)
        return Choice(d["label"], d["log_probability"])

    start = perf_counter()
    frames, agent = simulate(*args, select, count_tokens=model.count_tokens)
    seconds = perf_counter() - start
    if any(op.fallback for op in agent.opportunities):
        raise ValueError("technical fallback during frozen pilot")
    for op, d in zip(agent.opportunities, decisions, strict=True):
        frame = frames[op.tick - 1]
        d.update(
            tick=op.tick,
            event=op.event,
            executed=json.loads(canonical_json(asdict(frame.decisions[row["seat"]]))),
        )
    chain = digest((row["episode_id"], row["seat"], row["layout_hash"]))
    for tick, frame in enumerate(frames, 1):
        chain = event(frame, tick, row["episode_id"], chain)["checksum"]
    return dict(
        episode_id=row["episode_id"],
        seat=row["seat"],
        layout_hash=row["layout_hash"],
        seconds=seconds,
        decisions=decisions,
        ticks=len(frames),
        reason=frames[-1].state.reason,
        checksum=chain,
    )


def compare_prediction(saved, fresh):
    for key in ("tokens", "prompt_hash", "labels", "label"):
        if canonical_json(saved[key]) != canonical_json(fresh[key]):
            raise ValueError(f"changed prediction: {key}")
    labels = tuple(saved["labels"])
    original = score(saved["logits"], labels)
    if (
        original.label != saved["label"]
        or list(original.probabilities) != saved["probabilities"]
        or original.log_probability != saved["log_probability"]
    ):
        raise ValueError("invalid saved distribution")
    return check_reload(saved["logits"], fresh["logits"], labels)


def compare(saved, fresh):
    """Repeat the simulation with a reloaded model, ignoring only elapsed times."""
    fields = ("episode_id", "seat", "layout_hash", "ticks", "reason", "checksum")
    if any(saved[key] != fresh[key] for key in fields):
        raise ValueError("pilot trajectory changed")
    drift = 0.0
    for a, b in zip(saved["decisions"], fresh["decisions"], strict=True):
        for key in ("tick", "event", "executed"):
            if canonical_json(a[key]) != canonical_json(b[key]):
                raise ValueError(f"changed decision: {key}")
        drift = max(drift, compare_prediction(a, b))
    return drift


def summarize(records):
    decisions = [d for r in records for d in r["decisions"]]
    latency = distribution([d["seconds"] for d in decisions])
    simulation = distribution(
        [r["seconds"] - sum(d["seconds"] for d in r["decisions"]) for r in records]
    )

    # Excludes backpropagation, validation, checkpointing, retrieval and I/O.
    def forecast(games, calls):
        return {q: games * simulation[q] + calls * latency[q] for q in ("p50", "p95")}

    return dict(
        games=len(records),
        ticks=sum(r["ticks"] for r in records),
        outcomes=dict(Counter(r["reason"] for r in records)),
        no_choice=sum(not r["decisions"] for r in records),
        labels=dict(Counter(str(d["label"]) for d in decisions)),
        input_tokens=distribution([len(d["tokens"]) for d in decisions]),
        max_tokens=max(len(d["tokens"]) for d in decisions),
        latency_s=latency,
        timeout_s=3 * latency["p95"],
        simulation_s=simulation,
        rl_rollout_s=forecast(480, 1440),
        evaluation_s=forecast(1440, 3600),
    )


def main(run_id, out_id, check):
    for identifier in (run_id, out_id):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier):
            raise ValueError("invalid run ID")
    out = BASE / out_id
    if out.resolve() != out.absolute() or out.exists() != check:
        raise ValueError("linked, missing or existing output")
    monitor = Monitor(out)
    panel = load_panel(BASE / run_id, "pilot")
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    verify_files(MODEL, MANIFEST["sha256"])
    inputs = [
        CONFIG / "requirements.txt",
        CONFIG / "qwen.json",
        PUBLIC,
        *(ROOT / "scripts" / f"llm_{s}.py" for s in ("frozen", "model", "resources", "splits")),
        *(ROOT / "src/mas_sandbox/policies" / f"llm_{s}.py" for s in ("goal", "prompt", "scores")),
        ROOT / "src/mas_sandbox/runner/llm_goal.py",
        ROOT / "configs/cooperation.toml",
    ]
    identity = dict(
        model=MANIFEST,
        cache_limit_bytes=CACHE_LIMIT,
        packages=versions(),
        goals=list(GOALS.values()),
        inputs={str(p.relative_to(ROOT)): sha256(p) for p in inputs},
    )
    if check:
        report = json.loads((out / "run.json").read_text())
        if report["identity"] != identity:
            raise ValueError("changed model, environment or experiment inputs")
    else:
        out.mkdir(mode=0o700)
        report = dict(identity=identity, source=provenance())
        monitor.sample(force=True)
        model = FrozenModel()
        report["action_token_ids"] = model.ids
        examples = probes(config, panel, model, monitor)
        report["probes"] = benchmark(examples, model, monitor)
        monitor.sample(force=True)
        report["warmup_s"] = predict(model, examples[0])["seconds"]
        for key, row in panel.items():
            monitor.sample()
            save(out / f"{key}.json", episode(config, panel, row, model, monitor))
        mx = model.mx
        del model
        gc.collect()
        mx.clear_cache()
    monitor.sample(force=True)
    reloaded = FrozenModel()
    if reloaded.ids != report["action_token_ids"]:
        raise ValueError("changed action IDs")
    drift = 0.0
    examples = probes(config, panel, reloaded, monitor)
    for count in (1, 8):
        probe = report["probes"][str(count)]
        for prompt, d in zip(examples[:count], probe["decisions"], strict=True):
            fresh = predict(reloaded, prompt)
            drift = max(drift, compare_prediction(d, fresh))
        if distribution([d["seconds"] for d in probe["decisions"]]) != probe["latency_s"]:
            raise ValueError("probe summary mismatch")
    records = []
    for key, row in panel.items():
        monitor.sample()
        recorded = json.loads((out / f"{key}.json").read_text())
        fresh = episode(config, panel, row, reloaded, monitor)
        drift = max(drift, compare(recorded, fresh))
        records.append(recorded)
    verify_files(MODEL, MANIFEST["sha256"])
    monitor.sample(force=True)
    summary = summarize(records)
    if check:
        if summary != report["summary"]:
            raise ValueError("pilot summary mismatch")
    else:
        report.update(
            summary=summary,
            samples=monitor.samples,
            reload_max_error=drift,
            seconds=monotonic() - monitor.start,
            mlx_peak_bytes=reloaded.mx.get_peak_memory(),
        )
        save(out / "run.json", report)
    print(json.dumps(dict(summary=summary, reload_max_error=drift), sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm01-v1")
    parser.add_argument("--out-id", default="llm03-v2")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    main(args.run_id, args.out_id, args.check)
