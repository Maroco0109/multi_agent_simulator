"""Post-hoc LLM-06.6 sensitivity checks. Do not modify the registered decision."""

import json
from collections import Counter
from itertools import product
from statistics import fmean

from cooperation_pilot import percentile
from llm_sequence import BASE, FILES, ROOT, fingerprints, load_panel, read, summarize
from llm_timing_stats import _paired, _samples


def sensitivity(result):
    rows = result["per_layout"]
    difference = [row["rewards"]["two_cycle"] - row["rewards"]["two_uniform"] for row in rows]
    eligible = [row for row in result["proxy"]["per_layout"].values() if row["discordant_pairs"]]
    counts = Counter((r["terrain"], r["seat"]) for r in eligible)
    scores = [r["metrics"]["progress"]["rate"] for r in eligible]
    # Exhaust the 4^4 ordered bootstrap draws in this pilot. Bound the cost on other panels.
    alternative = None
    if 2 <= len(scores) <= 6:
        draws = [fmean(draw) for draw in product(scores, repeat=len(scores))]
        alternative = dict(
            draws=len(draws), lower=percentile(draws, 0.025), upper=percentile(draws, 0.975)
        )
    return dict(
        cycle_vs_uniform=_paired(difference, _samples(rows)),
        eligible_strata=len(counts),
        singleton_strata=sum(size == 1 for size in counts.values()),
        unstratified_progress=alternative,
    )


def review():
    out = BASE / "llm066-v1"
    run = read(out / "run.json")
    if run["contract"]["inputs"] != fingerprints(ROOT, FILES):
        raise ValueError("different collection inputs")
    groups = []
    for i, row in enumerate(load_panel().values(), 1):
        group = read(out / f"H-{i:02}.json")
        if any(group[k] != row[k] for k in ("episode_id", "layout_hash", "seat", "terrain")):
            raise ValueError("unpaired H layout")
        groups.append(group)
    result = summarize(groups)
    result["budget"] = {k: sum(g["budget"][k] for g in groups) for k in groups[0]["budget"]}
    if result != run["result"]:
        raise ValueError("different sequence statistics")
    return sensitivity(result)


if __name__ == "__main__":
    print(json.dumps(review(), indent=2, allow_nan=False))
