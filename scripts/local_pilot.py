"""Run the local ADV-06 pilot with replay verification; never pull a model."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

from mas_sandbox.policies.ollama import MODELS
from mas_sandbox.runner.episode import EpisodeRunner
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.telemetry.recorder import RunRecorder
from mas_sandbox.telemetry.replay import load_run, verify_run


def run(out, policy, model, mode, seed):
    scenario = load_scenario_config(Path("configs/resource_race_rooms.toml"))
    folder = out / f"{model or policy}-{mode}-{seed}".replace(":", "-")
    params = {"llm": {"model": model, "mode": mode, "budget": 4}} if model else {}
    recorder = RunRecorder(folder, record_observations=False)
    runner = EpisodeRunner(
        scenario, seed, [policy, "planner", "planner"], policy_params=params, listeners=[recorder]
    )
    result = runner.run()
    report = verify_run(load_run(folder))
    if not report.ok:
        raise ValueError(report)
    events = [
        json.loads(line)["agents"] for line in (folder / "events.jsonl").read_text().splitlines()
    ]
    if any(a["fallback"] for frame in events for a in frame):
        raise RuntimeError("unexpected runner fallback")
    meta = [
        a["metadata"]
        for frame in events
        for a in frame
        if a["agent_id"] == "agent_01" and a["latency_ns"] is not None
    ]

    def total(k):
        return sum(m.get(k, 0) for m in meta)

    return dict(
        policy=model or policy,
        mode=mode,
        seed=seed,
        ticks=report.ticks_checked,
        score=result.agents[0].score,
        status=result.agents[0].status.name,
        team_score=sum(a.score for a in result.agents),
        decisions=len(meta),
        calls=total("llm_calls"),
        input_tokens=total("input_tokens"),
        output_tokens=total("output_tokens"),
        model_seconds=round(total("llm_ns") / 1e9, 4),
        model_ticks=sum(m.get("llm_source") in ("model", "retained") for m in meta),
        budget_skips=sum(m.get("llm_error") == "budget" for m in meta),
        errors=sum(m.get("llm_error") not in (None, "budget") for m in meta),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", choices=MODELS)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    model = args.model
    cases = [(p, "none", s) for p in ("planner", "greedy", "utility") for s in range(3000, 3005)]
    if model:
        cases = [("llm", "goal", s) for s in range(3000, 3005)]
        if model == MODELS[0]:
            cases.extend(("llm", m, 3000) for m in ("tick", "interval", "event"))
        if subprocess.check_output(["ollama", "ps"], text=True).strip().count("\n"):
            parser.error("Ollama busy; run with no loaded models")
    with (args.out / ((model or "controls").replace(":", "-") + ".csv")).open("x") as file:
        try:
            for i, (policy, mode, seed) in enumerate(cases):
                row = run(args.out, policy, model, mode, seed)
                if i == 0:
                    writer = csv.DictWriter(file, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                file.flush()
                print(row, flush=True)
        finally:
            if model:
                subprocess.run(["ollama", "stop", model], check=True)


if __name__ == "__main__":
    main()
