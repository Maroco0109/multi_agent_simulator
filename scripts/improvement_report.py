"""Report paired ADV-07 results without querying a model or rerunning a simulation."""

import argparse
import json
from collections import Counter
from pathlib import Path

from mas_sandbox.rl.improvement import SEEDS
from mas_sandbox.rl.paired import summarize


def compare(base, candidate, scale=1):
    # Pair seed-level sums before dividing to avoid rounding the three-run means.
    stats = summarize(base, candidate)
    for key in ("mean", "median", "std", "delta"):
        if stats[key] is not None:
            stats[key] /= scale
    stats["ci95"] = [v / scale for v in stats["ci95"]]
    return stats


def report(folder):
    history = [json.loads(s) for s in (folder / "history.jsonl").read_text().splitlines()]
    audit = json.loads((folder / "audit.json").read_text())
    rows = audit["rows"]
    scores = {k: [r["score"] for r in group] for k, group in rows.items()}
    baseline = scores["baseline"]
    results = {}
    for key, group in rows.items():
        results[key] = compare(baseline, scores[key])
        results[key]["escapes"] = sum(r["escaped"] for r in group)
    sums = {}
    for method in ("llm", "random"):
        groups = [scores[f"{method}-{seed}"] for seed in SEEDS]
        sums[method] = [sum(pair) for pair in zip(*groups, strict=True)]
        results[method] = compare([s * len(SEEDS) for s in baseline], sums[method], len(SEEDS))
        counts = Counter(h["decision"] for h in history if h["method"] == method)
        results[method]["decisions"] = dict(counts)
        tested = sum(counts.values()) - counts["error"]
        results[method]["regression_rate"] = counts["regression"] / tested if tested else None
    results["llm_vs_random"] = compare(sums["random"], sums["llm"], len(SEEDS))
    results["usage"] = {
        k: sum(h.get(k, 0) for h in history) for k in ("inputs", "outputs", "seconds")
    }
    results["episodes"] = audit["episodes"]
    results["elapsed"] = audit["seconds"]
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(report(parser.parse_args().folder), indent=2))
