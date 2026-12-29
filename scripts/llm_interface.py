"""LLM-02. Verify B equivalence and replay mock decisions on the P panel only."""

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict
from time import monotonic

from cooperation_pilot import ROOT
from llm_resources import guard, snapshot
from llm_splits import BASE, load_panel, require_member, save

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import generate_world
from mas_sandbox.telemetry.cooperation_log import digest, event


def trace(spec, initial, config, seat, episode_id, mode, recorded=None):
    """Record executed actions separately from proposals. Replay consumes saved labels."""
    labels = iter(recorded or ())

    def mock(prompt):
        expected = prompt.labels[-1]
        label = expected if recorded is None else next(labels, None)
        if type(label) is not int or label != expected:
            raise ValueError("missing or incorrect mock choice")
        return Choice(label)

    if mode not in ("mock", "bypass"):
        raise ValueError("unknown mode")
    frames, agent = simulate(spec, initial, config, seat, mock if mode == "mock" else None)
    if list(labels):
        raise ValueError("extra mock choices")
    chain = digest((episode_id, seat, mode))
    ticks = []
    for number, frame in enumerate(frames, 1):
        chain = event(frame, number, episode_id, chain)["checksum"]
        decision = frame.decisions.get(seat)
        ticks.append(dict(checksum=chain, executed=asdict(decision) if decision else None))
    choices = []
    for op in agent.opportunities:
        row = asdict(op)
        del row["prompt"]
        row["prompt_hash"] = digest(op.prompt.text) if op.prompt else None
        choices.append(row)
    return json.loads(
        canonical_json(dict(choices=choices, ticks=ticks, reason=frames[-1].state.reason))
    )


def replay(spec, initial, config, seat, episode_id, mode, expected):
    labels = [c["proposed"] for c in expected["choices"] if c["proposed"] is not None]
    actual = trace(spec, initial, config, seat, episode_id, mode, labels)
    if canonical_json(actual) != canonical_json(expected):
        raise ValueError(f"replay mismatch {episode_id} {mode}")


def main(run_id, out_id, check):
    for name in (run_id, out_id):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
            raise ValueError("invalid run ID")
    out = BASE / out_id
    if out.resolve() != out.absolute() or (out.exists() and not check):
        raise ValueError("linked or existing output")
    start = last = monotonic()
    first = snapshot(ROOT)
    guard(first, first, 0, 0)
    panel = load_panel(BASE / run_id, "pilot")
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    if not check:
        out.mkdir(mode=0o700)
    totals = Counter()
    size = 0
    for key, row in panel.items():
        spec, initial = generate_world(config, row["seed"], row["terrain"])
        require_member(panel, row, spec, initial)
        args = spec, initial, config, row["seat"], key
        path = out / f"{key}.json"
        header = dict(
            version="llm02.v1", episode_id=key, seat=row["seat"], layout_hash=row["layout_hash"]
        )
        if check:
            record = json.loads(path.read_text())
            if record["header"] != header:
                raise ValueError("replay header mismatch")
        else:
            record = dict(header=header, bypass=trace(*args, "bypass"), mock=trace(*args, "mock"))
            save(path, record)
            record = json.loads(path.read_text())
        size += path.stat().st_size
        for mode in ("bypass", "mock"):
            run = record[mode]
            replay(*args, mode, run)
            totals[mode + "_ticks"] += len(run["ticks"])
            totals[mode + "_opportunities"] += len(run["choices"])
            totals[mode + "_errors"] += sum(c["fallback"] is not None for c in run["choices"])
            if monotonic() - last >= 5:
                guard(first, snapshot(ROOT), monotonic() - start, size)
                last = monotonic()
    end = snapshot(ROOT)
    guard(first, end, monotonic() - start, size)
    summary = dict(panel="P", episodes=len(panel), **totals)
    if check:
        if json.loads((out / "run.json").read_text())["summary"] != summary:
            raise ValueError("summary mismatch")
    else:
        save(
            out / "run.json",
            dict(summary=summary, initial=first, final=end, seconds=monotonic() - start),
        )
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="llm01-v1")
    parser.add_argument("--out-id", default="llm02-v1")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    main(options.run_id, options.out_id, options.check)
