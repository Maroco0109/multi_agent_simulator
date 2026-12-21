"""Recompute ADV-07 simulations using recorded proposals without model calls."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.evolution import DEFAULT, evaluate_cases, total
from mas_sandbox.rl.improvement import (
    AUDIT,
    GATE,
    ROUNDS,
    SEEDS,
    options,
    prompt,
    training,
    verdict,
)


def replay(records, frozen, measure):
    expected = [
        (seed, method, step)
        for seed in SEEDS
        for method in ("llm", "random")
        for step in range(1, ROUNDS + 1)
    ]
    if [(r["seed"], r["method"], r["step"]) for r in records] != expected:
        raise ValueError("Unexpected ADV-07 coverage or ordering")
    result = {"baseline": list(DEFAULT)}
    decisions = Counter()
    for seed in SEEDS:
        for method in ("llm", "random"):
            current, version, history, seen = DEFAULT, 0, [], {DEFAULT}
            rng = DeterministicRng(seed)
            for r in (r for r in records if (r["seed"], r["method"]) == (seed, method)):
                summary = total(measure(current, training(seed)))
                before = total(measure(current, GATE))
                menu = options(current, seen)
                checks = dict(
                    parent=list(current),
                    version=version,
                    summary=summary._asdict(),
                    before=before._asdict(),
                    prompt=prompt(current, summary, history, menu),
                )
                if r["choice"] not in menu:
                    raise ValueError("Invalid recorded choice")
                if method == "random" and r["choice"] != rng.choice(tuple(menu)):
                    raise ValueError("Random choice mismatch")
                candidate = menu[r["choice"]]
                seen.add(candidate)
                after = total(measure(candidate, GATE))
                decision = verdict(before, after)
                if decision == "accept":
                    current, version = candidate, version + 1
                checks.update(
                    candidate=list(candidate),
                    after=after._asdict(),
                    decision=decision,
                    active=list(current),
                )
                for key, value in checks.items():
                    if r.get(key) != value:
                        raise ValueError(f"ADV-07 mismatch at {seed}/{method}/{r['step']}: {key}")
                history.append(f"{r['choice']}: {decision}")
                decisions[decision] += 1
            result[f"{method}-{seed}"] = list(current)
    if result != frozen:
        raise ValueError("Frozen strategies mismatch")
    return dict(candidates=len(records), decisions=dict(decisions), frozen=result)


def audit(root: Path, workers: int) -> dict:
    if workers < 1:
        raise ValueError("Positive workers required")
    records = [json.loads(line) for line in (root / "history.jsonl").read_text().splitlines()]
    frozen = json.loads((root / "frozen.json").read_text())
    cache = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:

        def measure(genes, cases):
            key = tuple(genes), tuple(cases)
            if key not in cache:
                chunks = [cases[i : i + 5] for i in range(0, len(cases), 5)]
                cache[key] = [
                    r
                    for batch in pool.map(evaluate_cases, [genes] * len(chunks), chunks)
                    for r in batch
                ]
            return cache[key]

        result = replay(records, frozen, measure)
        original = json.loads((root / "audit.json").read_text())
        rows = {k: [r._asdict() for r in measure(tuple(g), AUDIT)] for k, g in frozen.items()}
        if original["cases"] != [list(c) for c in AUDIT] or original["rows"] != rows:
            raise ValueError("Held-out audit mismatch")
        result.update(
            unique_simulated_episodes=sum(map(len, cache.values())),
            final_audit_episodes=sum(map(len, rows.values())),
            audit=rows,
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    print(json.dumps(audit(args.root, args.workers), indent=2))
