"""SI-01: benchmark fixed FM and two local proposers without updating any strategy."""

import argparse
import csv
import json
import os
import re
import shutil
import statistics
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mas_sandbox.policies import ollama
from mas_sandbox.rl import improvement, si_maps
from mas_sandbox.rl.evolution import DEFAULT, evaluate_cases, total

MODELS = ("exaone3.5:7.8b", "qwen3.5:9b")


def cli(*args):
    return subprocess.check_output(
        ["ollama", *args],
        text=True,
        timeout=30,
        env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
    ).strip()


def resources():
    def sysctl(name):
        return subprocess.check_output(["sysctl", "-n", name], text=True).strip()

    used = re.search(r"used\s*=\s*([0-9.]+)M", sysctl("vm.swapusage"))
    if used is None:
        raise RuntimeError("Cannot measure swap usage")
    return dict(
        swap_mib=float(used[1]),
        pressure=int(sysctl("kern.memorystatus_vm_pressure_level")),
        free_mib=shutil.disk_usage(".").free // 2**20,
    )


def memory_limit(sample, initial):
    return sample["pressure"] != 1 or sample["swap_mib"] - initial["swap_mib"] >= 1024


def guard(sample, initial):
    if memory_limit(sample, initial):
        raise RuntimeError(
            "Memory limit reached. Review measurements before retrying with one worker."
        )


def write_csv(path, rows):
    with path.open("x") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def cpu(out, workers):
    cases = si_maps.PILOT
    chunks = [cases[i : i + 5] for i in range(0, len(cases), 5)]
    started = time.monotonic()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        groups = list(pool.map(evaluate_cases, [DEFAULT] * len(chunks), chunks))
    seconds = time.monotonic() - started
    games = [row for group in groups for row in group]
    write_csv(
        out / "games.csv",
        [dict(suffix=s, seed=n, **r._asdict()) for (s, n), r in zip(cases, games, strict=True)],
    )
    menu = improvement.options(DEFAULT, {DEFAULT})
    prompts = [
        improvement.prompt(DEFAULT, total(group), [], menu, games=len(group)) for group in groups
    ]
    if len(prompts) != 10 or len(set(prompts)) != 10:
        raise ValueError("Expected ten distinct pilot diagnostics")
    (out / "prompts.json").write_text(json.dumps(prompts, indent=2))
    return (
        prompts,
        tuple(menu),
        dict(
            workers=workers,
            games=len(games),
            seconds=seconds,
            games_per_sec=len(games) / seconds,
            totals=total(games)._asdict(),
        ),
    )


def measure(model, prompts, choices, initial, log):
    rows = []
    errors = 0
    if cli("ps").count("\n"):
        raise RuntimeError("Ollama busy, refusing to evict a resident model")
    guard(resources(), initial)
    try:
        for i, prompt in enumerate(prompts, 1):
            start = time.monotonic()
            try:
                choice, inputs, outputs = ollama.generate(model, prompt, choices, 30, 48)
                error = ""
                errors = 0
            except ollama.ModelError as exc:
                choice, inputs, outputs, error = "", None, None, exc.code
                errors += 1
            elapsed = time.monotonic() - start
            sample = resources()
            row = dict(
                model=model,
                diagnostic=i,
                choice=choice,
                error=error,
                inputs=inputs,
                outputs=outputs,
                seconds=elapsed,
                **sample,
            )
            print(json.dumps(row), file=log, flush=True)
            rows.append(row)
            if memory_limit(sample, initial) or errors >= 3:
                break
    finally:
        cli("stop", model)
    return rows


def summarize(rows, initial):
    stopped = any(memory_limit(r, initial) for r in rows)
    valid = [r for r in rows if not r["error"]]
    seconds = sum(r["seconds"] for r in rows)
    return dict(
        requests=len(rows),
        valid=len(valid),
        memory_stop=stopped,
        passed=not stopped
        and [r["diagnostic"] for r in rows] == list(range(1, 11))
        and len(valid) >= 9,
        seconds=seconds,
        first_seconds=rows[0]["seconds"],
        warm_median=statistics.median(r["seconds"] for r in rows[1:]) if len(rows) > 1 else None,
        inputs=sum(r["inputs"] for r in valid),
        outputs=sum(r["outputs"] for r in valid),
        choices=len({r["choice"] for r in valid}),
    )


def run(out, workers, models=MODELS):
    initial = resources()
    guard(initial, initial)
    ids = {s.split()[0]: s.split()[1] for s in cli("list").splitlines()[1:]}
    meta = dict(ollama=cli("--version"), models={m: ids[m] for m in models}, initial=initial)
    out.mkdir(parents=True, exist_ok=False)
    (out / "start.json").write_text(json.dumps(meta, indent=2))
    write_csv(out / "maps.csv", si_maps.manifest())
    prompts, choices, meta["cpu"] = cpu(out, workers)
    meta["after_cpu"] = resources()
    (out / "cpu.json").write_text(json.dumps(meta, indent=2))
    guard(meta["after_cpu"], initial)
    results = {}
    with (out / "requests.jsonl").open("x") as log:
        for model in models:
            rows = measure(model, prompts, choices, initial, log)
            results[model] = summarize(rows, initial)
            (out / "models.json").write_text(json.dumps(results, indent=2))
            print(model, results[model], flush=True)
            if results[model]["memory_stop"]:
                break
    meta["results"] = results
    meta["end"] = resources()
    meta["selected"] = next((m for m in results if results[m]["passed"]), None)
    meta["not_run"] = [m for m in models if m not in results]
    (out / "report.json").write_text(json.dumps(meta, indent=2))
    guard(meta["end"], initial)
    if any(r["memory_stop"] for r in results.values()):
        raise RuntimeError("Pilot stopped by memory guard; partial results saved")
    if not meta["selected"]:
        raise RuntimeError("No model passed SI-01")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    parser.add_argument(
        "--model", choices=MODELS, help="Run one model in isolation after a memory stop"
    )
    args = parser.parse_args()
    run(args.out, args.workers, (args.model,) if args.model else MODELS)
